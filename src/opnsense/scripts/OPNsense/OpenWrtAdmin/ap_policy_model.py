"""Pure desired-state profiles, target mapping, conflict detection and UCI planning.

Never execute SSH or accept raw shell/UCI snippets. Only explicitly owned options
are changed. Identity/hardware paths and unmanaged options remain on each AP.
"""
import copy
import hashlib
import ipaddress
import json
import re
import uuid

SCOPES=('radio','wifi','roaming','network','firewall','system')
SECRET_OPTIONS={'key','auth_secret','acct_secret','r0kh','r1kh'}
KEEP='__KEEP_SECRET__'
# (widget, allowed values or bounds, description). Every editable option is explicit.
FIELDS={
 'radio':{
  'country':('text',None,'Two-letter regulatory country; must match the deployment.'),
  'htmode':('select',['NOHT','HT20','HT40','VHT20','VHT40','VHT80','VHT160','HE20','HE40','HE80','HE160','EHT20','EHT40','EHT80','EHT160','EHT320'],'Width/mode; validated against the target radio.'),
  'channel':('text',None,'Unmanaged unless selected. auto or a supported channel; not central coordination.'),
  'txpower':('number',[0,40],'Power limit in dBm; regulatory/driver limits still apply.'),
  'cell_density':('select',['0','1','2','3'],'Driver cell-density setting.'),
  'disabled':('select',['0','1'],'Explicit radio shutdown affects its SSIDs.')},
 'wifi':{
  'ssid':('text',None,'Wireless network name (up to 32 UTF-8 bytes).'),
  'encryption':('select',['none','psk2','psk2+ccmp','sae','sae-mixed','owe'],'Supported personal/open security modes; no silent security conversion.'),
  'key':('secret',None,'Leave unmanaged to retain each AP key. Stored keys are never read back.'),
  'network':('list',None,'Existing or planned OpenWrt logical networks.'),
  'hidden':('select',['0','1'],'Hide SSID announcement.'),
  'isolate':('select',['0','1'],'Client isolation.'),
  'disabled':('select',['0','1'],'Explicitly disable this SSID.'),
  'maxassoc':('number',[1,512],'Maximum associated clients.'),
  'dtim_period':('number',[1,255],'DTIM period.'),
  'ieee80211w':('select',['0','1','2'],'Management-frame protection; SAE/OWE require compatible protection.')},
 'roaming':{
  'ieee80211r':('select',['0','1'],'Fast transition; disabled remains disabled unless selected.'),
  'mobility_domain':('text',None,'Four hexadecimal digits, shared by the intended roaming domain.'),
  'ft_over_ds':('select',['0','1'],'FT over the distribution system.'),
  'ft_psk_generate_local':('select',['0','1'],'Generate FT PSK keys locally where supported.'),
  'ieee80211k':('select',['0','1'],'Neighbor reports.'),
  'bss_transition':('select',['0','1'],'802.11v transition management.'),
  'rrm_neighbor_report':('select',['0','1'],'RRM neighbor reports.'),
  'rrm_beacon_report':('select',['0','1'],'RRM beacon reports.')},
 'network':{
  'device':('text',None,'Logical interface/bridge-VLAN device.'),
  'proto':('select',['none','static','dhcp','dhcpv6'],'Management reachability is mandatory; shared profiles never copy IP addresses.'),
  'type':('select',['bridge','8021q','8021ad'],'Network device type.'),
  'name':('text',None,'Device name; immutable for an existing selector.'),
  'ports':('list',None,'Bridge ports or DSA VLAN membership (for example lan1:t, lan2:u*).'),
  'ifname':('text',None,'Parent device for an 802.1Q/802.1ad device.'),
  'vid':('number',[1,4094],'802.1Q/802.1ad VLAN ID.'),
  'vlan':('number',[1,4094],'DSA bridge VLAN ID.'),
  'vlan_filtering':('select',['0','1'],'Bridge VLAN filtering can interrupt management; timed rollback is mandatory.'),
  'stp':('select',['0','1'],'Bridge spanning tree.'),
  'igmp_snooping':('select',['0','1'],'Bridge multicast snooping.'),
  'mtu':('number',[576,9000],'Maximum transmission unit.'),
  'delegate':('select',['0','1'],'IPv6 prefix delegation.'),
  'ip6assign':('number',[0,64],'IPv6 assignment length.'),
  'metric':('number',[0,65535],'Route metric.')},
 'firewall':{
  'name':('text',None,'Rule display name.'),
  'src':('text',None,'Existing firewall source zone; * means any.'),
  'dest':('text',None,'Existing destination zone.'),
  'proto':('select',['tcp','udp','tcp udp','icmp','icmpv6','all'],'IP protocol.'),
  'src_ip':('list',None,'Source addresses/subnets.'),
  'dest_ip':('list',None,'Destination addresses/subnets.'),
  'src_port':('text',None,'Port, range or space-separated ports.'),
  'dest_port':('text',None,'Port, range or space-separated ports.'),
  'target':('select',['ACCEPT','REJECT','DROP'],'Rule action. Zone policies are not cloned.'),
  'family':('select',['any','ipv4','ipv6'],'Address family.'),
  'enabled':('select',['0','1'],'Enable this rule.')},
 'system':{
  'timezone':('text',None,'POSIX timezone; hostname and log destination remain untouched.'),
  'zonename':('text',None,'IANA timezone name.'),
  'log_size':('number',[16,4096],'AP local RAM log buffer KiB; not collector retention.'),
  'conloglevel':('number',[1,8],'Console logging level.'),
  'cronloglevel':('number',[0,8],'Cron logging level.')} }
NETWORK_OPTIONS={
 'interface':{'device','proto','delegate','ip6assign','metric','mtu'},
 'device':{'type','name','ports','ifname','vid','vlan_filtering','stp','igmp_snooping','mtu'},
 'bridge-vlan':{'device','vlan','ports'} }

class PolicyError(ValueError): pass

def ident(value):
 try:return str(uuid.UUID(value))
 except (ValueError,TypeError,AttributeError):raise PolicyError('Invalid identifier.')

def bounded(value,limit=128):
 if not isinstance(value,str) or not value.strip() or len(value.encode())>limit or any(ord(c)<32 for c in value):
  raise PolicyError('Invalid name or value.')
 return value

def token(value):
 if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}',value):raise PolicyError('Invalid section/device name.')
 return value

def band_of(row):
 return row.get('band') or {'11g':'2g','11a':'5g'}.get(row.get('hwmode'))

def option(scope,name,value):
 if name not in FIELDS[scope]:raise PolicyError('Unsupported owned option: '+name)
 widget,limits,_=FIELDS[scope][name]
 if value is None:return None  # Explicit option deletion, not an unmanaged field.
 if widget=='list':
  if isinstance(value,str):value=value.split()
  if not isinstance(value,list) or not 1<=len(value)<=32:raise PolicyError('A bounded nonempty list is required.')
  return [bounded(x,128) for x in value]
 if not isinstance(value,(str,int)) or isinstance(value,bool):raise PolicyError('Scalar option value required.')
 value=str(value)
 if widget=='number':
  if not re.fullmatch(r'\d{1,5}',value) or not limits[0]<=int(value)<=limits[1]:raise PolicyError('Numeric option is outside supported bounds.')
 if widget=='select' and value not in limits:raise PolicyError('Unsupported option value.')
 if widget in ('text','secret'):bounded(value,128 if widget=='secret' else 256)
 if name=='ssid' and len(value.encode())>32:raise PolicyError('SSID exceeds 32 bytes.')
 if scope=='radio' and name=='country' and not re.fullmatch('[A-Z]{2}',value):raise PolicyError('Country must be two uppercase letters.')
 if scope=='radio' and name=='channel' and not (value=='auto' or re.fullmatch(r'\d{1,3}',value)):raise PolicyError('Invalid channel.')
 if name=='mobility_domain' and not re.fullmatch('[a-fA-F0-9]{4}',value):raise PolicyError('Mobility domain must be four hexadecimal digits.')
 if name=='key' and value!=KEEP and not (8<=len(value)<=63 or re.fullmatch('[a-fA-F0-9]{64}',value)):raise PolicyError('Personal Wi-Fi key must be 8–63 characters or a 64-digit PSK.')
 if scope=='firewall' and name in ('src_port','dest_port'):
  for part in value.split():
   if not re.fullmatch(r'\d{1,5}(?:-\d{1,5})?',part) or any(not 1<=int(x)<=65535 for x in part.split('-')):raise PolicyError('Invalid firewall port/range.')
 if scope=='firewall' and name in ('src_ip','dest_ip'):
  for ip in value: # list handled above; kept here for scalar-only defensive use
   pass
 return value

def validate_profile(profile,old=None):
 if not isinstance(profile,dict) or set(profile)-{'id','name','scope','entries','revision','description','origin'}:raise PolicyError('Invalid profile fields.')
 p=copy.deepcopy(profile);p['id']=ident(p.get('id') or str(uuid.uuid4()));bounded(p.get('name'),80)
 scope=p.get('scope')
 if scope not in SCOPES:raise PolicyError('Unknown profile scope.')
 entries=p.get('entries')
 if not isinstance(entries,list) or not 1<=len(entries)<=32:raise PolicyError('Select 1–32 profile entries.')
 old_entries={e['id']:e for e in (old or {}).get('entries',[])};seen=set()
 for e in entries:
  if not isinstance(e,dict) or set(e)-{'id','selector','values','create','origin'}:raise PolicyError('Invalid profile entry.')
  e['id']=ident(e.get('id') or str(uuid.uuid4()))
  if e['id'] in seen:raise PolicyError('Duplicate profile entry.')
  seen.add(e['id']);sel=e.get('selector');values=e.get('values')
  if not isinstance(sel,dict) or not isinstance(values,dict) or not values:raise PolicyError('A selector and explicitly owned options are required.')
  kind=sel.get('kind')
  allowed={
   'radio':{'radio'},'wifi':{'ssid'},'roaming':{'ssid'},'network':{'interface','device','bridge-vlan'},'firewall':{'rule'},'system':{'system'} }
  if kind not in allowed[scope]:raise PolicyError('Selector does not match profile scope.')
  if set(sel)-{'kind','band','ssid','name','device','vlan','role'}:raise PolicyError('Unsupported selector field.')
  if kind=='radio':
   if sel.get('band') not in ('2g','5g','6g'):raise PolicyError('Choose a radio band.')
   bounded(sel.get('role') or 'radio',64)
  if kind=='ssid':
   bounded(sel.get('ssid'),32)
   if sel.get('band','all') not in ('all','2g','5g','6g'):raise PolicyError('Invalid SSID band.')
  if kind in ('interface','device'):token(sel.get('name'))
  if kind=='bridge-vlan':token(sel.get('device'));option('network','vlan',sel.get('vlan'))
  if kind=='rule':bounded(sel.get('name'),80)
  normalized={}
  for k,v in values.items():
   if not isinstance(k,str):raise PolicyError('Invalid option name.')
   if scope=='network' and k not in NETWORK_OPTIONS[kind]:raise PolicyError('Option is not valid for this network section.')
   v=option(scope,k,v)
   if k in SECRET_OPTIONS and v==KEEP:
    prior=old_entries.get(e['id'],{}).get('values',{}).get(k)
    if prior is None:raise PolicyError('No stored secret exists to preserve.')
    v=prior
   normalized[k]=v
  e['values']=normalized
  if type(e.get('create',False)) is not bool:raise PolicyError('Invalid creation flag.')
  if e.get('create') and scope not in ('wifi','network','firewall'):raise PolicyError('This scope cannot create sections.')
  if 'origin' in e and (not isinstance(e['origin'],dict) or set(e['origin'])-{'router_uuid','section'}):raise PolicyError('Invalid import metadata.')
 p['description']=str(p.get('description',''))[:512]
 return p

def redact_profile(profile):
 p=copy.deepcopy(profile)
 for e in p.get('entries',[]):
  for k in e['values']:
   if k in SECRET_OPTIONS and e['values'][k] is not None:e['values'][k]=KEEP
 return p

def package(scope):return {'radio':'wireless','wifi':'wireless','roaming':'wireless','network':'network','firewall':'firewall','system':'system'}[scope]

def import_entries(snapshot,scope,source_uuid,include_secrets=False):
 """Build safe candidates; shared identity options/channels are not selected."""
 if scope not in SCOPES:raise PolicyError('Unknown import scope.')
 sections=snapshot['configs'].get(package(scope),{});out=[]
 for section,row in sections.items():
  typ=row.get('.type');sel=None
  if scope=='radio' and typ=='wifi-device':sel=dict(kind='radio',band=band_of(row),role=section)
  elif scope in ('wifi','roaming') and typ=='wifi-iface' and row.get('mode')=='ap':
   radio=snapshot['configs']['wireless'].get(row.get('device'),{})
   sel=dict(kind='ssid',ssid=row.get('ssid',''),band=band_of(radio) or 'all')
  elif scope=='network' and typ in NETWORK_OPTIONS and section!='loopback':
   if typ=='interface' and not row.get('.anonymous'):sel=dict(kind=typ,name=section)
   elif typ=='device' and row.get('name'):sel=dict(kind=typ,name=row['name'])
   elif typ=='bridge-vlan' and row.get('device') and row.get('vlan'):sel=dict(kind=typ,device=row['device'],vlan=str(row['vlan']))
  elif scope=='firewall' and typ=='rule' and row.get('name'):sel=dict(kind='rule',name=row['name'])
  elif scope=='system' and typ=='system':sel=dict(kind='system')
  if not sel:continue
  values={k:copy.deepcopy(v) for k,v in row.items() if k in FIELDS[scope] and (include_secrets or k not in SECRET_OPTIONS)}
  if scope=='radio':values.pop('channel',None);values.pop('disabled',None)
  if scope=='network':values={k:v for k,v in values.items() if k in NETWORK_OPTIONS[typ]}
  # UCI may represent single network tokens as strings. Normalize selected fields.
  try:values={k:option(scope,k,v) for k,v in values.items()}
  except PolicyError:continue  # Unsupported legacy options remain unmanaged, not translated.
  if not values:continue
  entry=dict(id=str(uuid.uuid4()),selector=sel,values=values,create=False,origin=dict(router_uuid=source_uuid,section=section))
  # Same SSID/band on two radios may share a single entry only if all owned values agree.
  prior=next((e for e in out if e['selector']==sel),None)
  if prior:
   if prior['values']!=values:raise PolicyError('Same selector has differing source settings; import narrower entries or resolve source differences first.')
  else:out.append(entry)
 return out

def matches(selector,configs):
 kind=selector['kind'];sections=configs['wireless'] if kind in ('radio','ssid') else configs.get('network' if kind in NETWORK_OPTIONS else 'firewall' if kind=='rule' else 'system',{})
 out=[]
 for name,row in sections.items():
  yes=False
  if kind=='radio':yes=row.get('.type')=='wifi-device' and band_of(row)==selector['band']
  elif kind=='ssid':
   radio=configs['wireless'].get(row.get('device'),{})
   yes=row.get('.type')=='wifi-iface' and row.get('mode')=='ap' and row.get('ssid')==selector['ssid'] and selector.get('band','all') in ('all',band_of(radio))
  elif kind=='interface':yes=row.get('.type')=='interface' and name==selector['name'] and not row.get('.anonymous')
  elif kind=='device':yes=row.get('.type')=='device' and row.get('name')==selector['name']
  elif kind=='bridge-vlan':yes=row.get('.type')=='bridge-vlan' and row.get('device')==selector['device'] and str(row.get('vlan'))==str(selector['vlan'])
  elif kind=='rule':yes=row.get('.type')=='rule' and row.get('name')==selector['name']
  elif kind=='system':yes=row.get('.type')=='system'
  if yes:out.append(name)
 return out

def normalized_value(value,scope,key):
 if value is None:return None
 if FIELDS[scope][key][0]=='list':return value if isinstance(value,list) else str(value).split()
 return str(value)

def plan_target(profiles,member,snapshot):
 """Resolve explicit profile ownership; conflicts require an AP override."""
 configs=copy.deepcopy(snapshot['configs']);proposals={};creates={};warnings=[]
 bindings=member.get('bindings',{});override=member.get('overrides',[])
 def put(pkg,section,key,value,owner,scope):
  proposals.setdefault((pkg,section,key),[]).append(dict(value=value,owner=owner,scope=scope))
 for p in profiles:
  scope=p['scope'];pkg=package(scope)
  for e in p['entries']:
   sel=e['selector'];targets=matches(sel,configs)
   if not targets and sel['kind']=='ssid' and e['values'].get('ssid'):
    targets=matches(dict(sel,ssid=e['values']['ssid']),configs)
   if not targets and sel['kind']=='rule' and e['values'].get('name'):
    targets=matches(dict(sel,name=e['values']['name']),configs)
   if sel['kind']=='radio':
    bound=bindings.get(e['id'])
    if not bound and e.get('origin',{}).get('router_uuid')==member['router_uuid']:
     bound=e['origin'].get('section')
    if bound:
     if bound not in targets:raise PolicyError('Radio mapping no longer matches the requested band.')
     targets=[bound]
    if len(targets)!=1:raise PolicyError('Map radio '+sel.get('role',sel['band'])+' explicitly on this AP; band match is missing or ambiguous.')
   if not targets and e.get('create'):
    if sel['kind']=='ssid':
     bound=bindings.get(e['id']);radios=[n for n,r in configs['wireless'].items() if r.get('.type')=='wifi-device' and sel.get('band','all') in ('all',band_of(r))]
     if bound:
      if bound not in radios:raise PolicyError('New SSID requires a valid mapped target radio.')
      radios=[bound]
     if len(radios)!=1:raise PolicyError('Map the radio for the new SSID explicitly.')
     name='owa_'+e['id'].replace('-','')[:16];initial={'.type':'wifi-iface','.anonymous':False,'device':radios[0],'mode':'ap','ssid':sel['ssid']}
    elif sel['kind']=='interface':name=sel['name'];initial={'.type':'interface','.anonymous':False,'proto':'none'}
    elif sel['kind']=='device':name='owa_'+e['id'].replace('-','')[:16];initial={'.type':'device','.anonymous':False,'name':sel['name']}
    elif sel['kind']=='bridge-vlan':name='owa_'+e['id'].replace('-','')[:16];initial={'.type':'bridge-vlan','.anonymous':False,'device':sel['device'],'vlan':str(sel['vlan'])}
    elif sel['kind']=='rule':name='owa_'+e['id'].replace('-','')[:16];initial={'.type':'rule','.anonymous':False,'name':sel['name']}
    else:raise PolicyError('Cannot create this selector.')
    if name in configs[pkg]:raise PolicyError('Managed section name collides with existing AP configuration.')
    configs[pkg][name]=initial;creates[(pkg,name)]=initial;targets=[name]
   if not targets:raise PolicyError('Target selector not found; explicitly allow creation or select an existing target.')
   if sel['kind'] not in ('ssid','radio') and len(targets)>1:raise PolicyError('Target selector is ambiguous.')
   for target in targets:
    for k,v in e['values'].items():put(pkg,target,k,v,p['name'],scope)
 # Overrides are target-specific and explicit, never a silent profile priority.
 overrides={}
 for item in override:
  if not isinstance(item,dict) or set(item)!={'package','section','option','value','scope'}:raise PolicyError('Invalid AP override.')
  pkg,sec,key=item['package'],item['section'],item['option'];scope=item['scope']
  if scope not in SCOPES or package(scope)!=pkg or sec not in configs[pkg]:raise PolicyError('Override must target an existing/planned section.')
  typ=configs[pkg][sec].get('.type');allowed_type={'radio':'wifi-device','wifi':'wifi-iface','roaming':'wifi-iface','firewall':'rule','system':'system'}
  if scope=='network' and (typ not in NETWORK_OPTIONS or key not in NETWORK_OPTIONS[typ]):raise PolicyError('Invalid network override.')
  if scope in allowed_type and typ!=allowed_type[scope]:raise PolicyError('Override scope/type mismatch.')
  value=option(scope,key,item['value']);address=(pkg,sec,key)
  if address in overrides:raise PolicyError('Duplicate AP override.')
  overrides[address]=dict(value=value,owner='AP override',scope=scope)
 for address,value in overrides.items():proposals[address]=[value]
 ops=[];evidence=[]
 for address,items in proposals.items():
  pkg,sec,key=address;scope=items[0]['scope']
  values={json.dumps(i['value'],sort_keys=True) for i in items}
  if len(values)>1:raise PolicyError('Profile conflict at '+'.'.join(address)+'; resolve it or set an explicit AP override.')
  desired=items[0]['value'];before=normalized_value(configs[pkg][sec].get(key),scope,key)
  if desired is None:configs[pkg][sec].pop(key,None)
  else:configs[pkg][sec][key]=desired
  owners=list(dict.fromkeys(i['owner'] for i in items))
  evidence.append(dict(package=pkg,section=sec,option=key,before=before,after=desired,owners=owners,scope=scope,changed=before!=desired))
  if before!=desired:ops.append(dict(package=pkg,section=sec,option=key,value=desired))
 # Include creation defaults as owned operations even if entry values already matched them.
 for (pkg,sec),initial in creates.items():
  vals={k:v for k,v in configs[pkg][sec].items() if not k.startswith('.')}
  ops=[o for o in ops if (o['package'],o['section'])!=(pkg,sec)]
  ops.insert(0,dict(package=pkg,section=sec,create=initial['.type'],values=vals))
 validate_effective(snapshot,configs,ops)
 if any(o['package']=='network' for o in ops):warnings.append('Network/VLAN changes can interrupt management. Native timed rollback and reachability checks are mandatory.')
 if any(o['package']=='wireless' for o in ops):warnings.append('Wireless changes may interrupt clients or require DFS CAC; failed/late radio checks roll back rather than claiming success.')
 if any(o['package']=='firewall' for o in ops):warnings.append('Firewall changes can interrupt access; native timed rollback protects unconfirmed changes.')
 return dict(operations=ops,effective=configs,evidence=evidence,warnings=warnings)

def addresses(row):
 raw=row.get('ipaddr',[]);raw=raw if isinstance(raw,list) else str(raw).split()
 return [str(ipaddress.ip_interface(x).ip) for x in raw if x]

def validate_effective(snapshot,configs,ops):
 original=snapshot['configs'];address=snapshot.get('address');net=configs.get('network',{});wifi=configs.get('wireless',{})
 # Address/proto/protected management interface must survive every shared profile.
 if address:
  owners=[n for n,r in original.get('network',{}).items() if r.get('.type')=='interface' and address in addresses(r)]
  if not owners:raise PolicyError('Static management interface could not be identified; refuse network/wireless apply until inventory is correct.')
  for n in owners:
   if address not in addresses(net[n]) or net[n].get('proto')!=original['network'][n].get('proto'):raise PolicyError('Management address/protocol must be preserved.')
 for op in ops:
  pkg,sec=op['package'],op['section'];row=configs[pkg][sec];typ=row['.type']
  if pkg=='wireless' and typ=='wifi-device':
   cap=snapshot.get('radio_caps',{}).get(sec,{})
   if op.get('option')=='channel' and row.get('channel')!='auto':
    if str(row['channel']) not in {str(x) for x in cap.get('channels',[])}:raise PolicyError('Requested channel is not advertised as usable by this target radio.')
   if op.get('option')=='htmode' and row.get('htmode') not in cap.get('htmodes',[]):raise PolicyError('Requested width/mode is not supported by this target radio.')
  if pkg=='network':
   if typ=='device' and row.get('name'):
    token(row['name'])
    prior=original.get('network',{}).get(sec,{})
    if prior.get('name') and prior['name']!=row['name']:raise PolicyError('Device identity cannot be renamed through a shared profile.')
   if typ=='device' and row.get('type') in ('8021q','8021ad'):
    if not row.get('ifname') or str(row.get('vid','')) not in map(str,range(1,4095)):raise PolicyError('VLAN devices require a parent device and VLAN ID 1–4094.')
   if typ=='interface' and row.get('proto')=='static' and not addresses(row):raise PolicyError('Static interfaces require per-device addresses; shared profiles do not copy addresses.')
   if typ=='bridge-vlan' and str(row.get('vlan','')) not in map(str,range(1,4095)):raise PolicyError('Invalid VLAN.')
   for field in ['ports','device','ifname']:
    ports=row.get(field,[]);ports=ports if isinstance(ports,list) else str(ports).split()
    devices={r.get('name') for r in net.values() if r.get('.type')=='device'}|set(snapshot.get('ports',[]))
    devices|={str(r.get('device'))+'.'+str(r.get('vlan')) for r in net.values() if r.get('.type')=='bridge-vlan'}
    for port in ports:
     base=port.split(':')[0];token(base)
     if field=='ports' and ':' in port and not re.fullmatch(r'[a-zA-Z0-9_.-]+:[tu]\*?',port):raise PolicyError('Invalid DSA port membership.')
     if base not in devices:raise PolicyError('Network device/port is absent on this AP; map it with an explicit AP override.')
  if pkg=='firewall':
   zones={r.get('name') for r in configs['firewall'].values() if r.get('.type')=='zone'}
   for field in ['src','dest']:
    if row.get(field) and row[field] not in zones|{'*'}:raise PolicyError('Firewall zone does not exist on the target AP.')
   for field in ['src_ip','dest_ip']:
    ips=row.get(field,[]);ips=ips if isinstance(ips,list) else str(ips).split()
    try:
     for ip in ips:ipaddress.ip_network(ip,strict=False)
    except ValueError:raise PolicyError('Invalid firewall IP/subnet.')
 for sec,row in wifi.items():
  if row.get('.type')!='wifi-iface' or row.get('mode')!='ap':continue
  if str(row.get('disabled','0'))=='1' or str(wifi.get(row.get('device'),{}).get('disabled','0'))=='1':continue
  network=row.get('network',[]);network=network if isinstance(network,list) else str(network).split()
  if not network or any(n not in net for n in network):raise PolicyError('Enabled SSID references a missing logical network.')
  encryption=row.get('encryption','none')
  if any(o['package']=='wireless' and o['section']==sec for o in ops):
   if encryption.startswith(('psk','sae')) and not row.get('key'):raise PolicyError('Enabled personal-security SSID requires a key.')
   if encryption in ('sae','owe') and str(row.get('ieee80211w','2'))!='2':raise PolicyError('SAE/OWE requires management-frame protection.')
   if str(row.get('ieee80211r','0'))=='1' and encryption.startswith('sae') and any(o.get('option') in ('ieee80211r','encryption','ft_psk_generate_local') and o['section']==sec for o in ops):
    raise PolicyError('FT with SAE is not enabled by this first supported policy schema; preserve it unmanaged or use a validated personal-PSK configuration.')
   if str(row.get('ieee80211r','0'))=='1' and not re.fullmatch('[a-fA-F0-9]{4}',row.get('mobility_domain','')):
    # Existing working auto-generated FT domains can remain, but enabling/changing FT must be explicit.
    if any(o.get('option') in ('ieee80211r','mobility_domain') and o['section']==sec for o in ops):raise PolicyError('Changing FT requires an explicit mobility domain.')


def redact_plan(plan):
 # Positive allowlist: the private before/raw_files/effective/operations must
 # never reach an authenticated browser or exception message.
 p={k:copy.deepcopy(plan[k]) for k in ('router_uuid','evidence','warnings') if k in plan}
 p['changes']=len(plan.get('operations',[]))
 for row in p.get('evidence',[]):
  if row['option'] in SECRET_OPTIONS:
   row['before']='[set]' if row['before'] is not None else None;row['after']='[set]' if row['after'] is not None else None
 return p


def compare_profiles(left,right):
 if left['scope']!=right['scope']:raise PolicyError('Compare/merge profiles of the same scope.')
 def flatten(p):
  result={}
  for e in p['entries']:
   selector=json.dumps(e['selector'],sort_keys=True)
   for k,v in e['values'].items():result[(selector,k)]=(e,v)
  return result
 a,b=flatten(left),flatten(right);rows=[]
 for sel,key in sorted(set(a)|set(b)):
  av=a.get((sel,key));bv=b.get((sel,key));different=av is None or bv is None or av[1]!=bv[1]
  def public(item):return None if item is None else '[set]' if key in SECRET_OPTIONS and item[1] is not None else item[1]
  rows.append(dict(key=json.dumps(json.loads(sel),sort_keys=True,separators=(',',':'))+'|'+key,selector=json.loads(sel),option=key,left=public(av),right=public(bv),left_present=av is not None,right_present=bv is not None,conflict=av is not None and bv is not None and different,different=different))
 return rows


def merge_profiles(left,right,name,choices):
 rows=compare_profiles(left,right);entries={}
 for row in rows:
  key=json.dumps(row['selector'],sort_keys=True);choice=choices.get(row['key'])
  if row['conflict'] and choice not in ('left','right'):raise PolicyError('Resolve every conflicting option explicitly.')
  side=left if choice=='left' or (not choice and row['left_present']) else right
  source=next(e for e in side['entries'] if e['selector']==row['selector'] and row['option'] in e['values'])
  if key not in entries:entries[key]=dict(copy.deepcopy(source),id=str(uuid.uuid4()),values={})
  entries[key]['values'][row['option']]=source['values'][row['option']]
 return validate_profile(dict(id=str(uuid.uuid4()),name=name,scope=left['scope'],entries=list(entries.values())))
