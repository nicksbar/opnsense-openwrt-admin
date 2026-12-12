<style>
.owa-policy-entry{border:1px solid #777;border-radius:4px;padding:12px;margin:12px 0}.owa-policy-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:8px}.owa-policy-field{padding:8px;border:1px solid #777}.owa-policy-field input:not([type=checkbox]),.owa-policy-field select{width:100%}.owa-policy-provenance{font-size:90%;opacity:.8}.owa-policy-card{padding:10px;border-bottom:1px solid #777}.owa-policy-table td{overflow-wrap:anywhere;white-space:pre-wrap}

/* Scoped explicit control palette: the dark theme sets light text globally,
   while native form controls can retain a white background. Keep the pair. */
.owa-policy{padding:16px}.owa-policy .panel-body{padding:18px}
.owa-policy .form-control{display:block;width:100%;max-width:100%;height:auto;min-height:36px;padding:7px 10px;color:#222;background-color:#fff;border:1px solid #767676;border-radius:4px;box-sizing:border-box}
.owa-policy .form-control::placeholder{color:#595959;opacity:1}
.owa-policy .form-control:focus{outline:2px solid #1676b8;outline-offset:2px;border-color:#1676b8}
.owa-policy .form-control:disabled{color:#555;background-color:#e9e9e9;opacity:1}
.owa-policy select.form-control{background-repeat:no-repeat;background-position:right 10px center;padding-right:32px}
.owa-policy select option{color:#222;background-color:#fff}
.owa-policy .form-group{display:block;margin-bottom:18px;max-width:760px}
.owa-policy .form-group>label{display:block;margin-bottom:6px;font-weight:600}
.owa-policy .form-inline{display:flex;flex-wrap:wrap;align-items:end;gap:10px;margin:12px 0}
.owa-policy .form-inline>.form-control{width:auto;min-width:170px;flex:1}
.owa-policy .btn{margin:4px 6px 4px 0;white-space:normal}
.owa-policy-field>label{display:block;margin:6px 0}.owa-policy input[type=checkbox]{margin-right:7px}
.owa-policy .owa-import-choice{display:block;padding:12px;margin:8px 0;border:1px solid #888;border-radius:4px;cursor:pointer}
.owa-policy .owa-import-choice small{display:block;margin-left:22px}
.owa-policy .owa-policy-card{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.owa-policy .owa-policy-card p{flex-basis:100%}
.owa-policy-fields{grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr))}
</style>
<div class="content-box owa-policy">
 <h3>{{ lang._('Configuration') }}</h3>
 <p>{{ lang._('Profiles own only selected options. One group per AP, with explicit radio mappings and AP overrides. Nothing applies until you compare live APs and approve the resulting plan. Unmanaged settings remain on each AP.') }}</p>
 <div class="alert alert-warning">{{ lang._('Network/VLAN, firewall and Wi-Fi changes can interrupt access. Applies run sequentially, canary first, using native OpenWrt timed rollback. Management addresses, hardware paths, hostnames and NAS identities are not cloned. Auto channels are AP-local, not centrally coordinated.') }}</div>
 <p id="policyStatus" role="status" aria-live="polite"></p>
 <ul class="nav nav-tabs" role="tablist">
  <li class="active"><a href="#profiles" data-toggle="tab" role="tab">{{ lang._('Profiles') }}</a></li>
  <li><a href="#groups" data-toggle="tab" role="tab">{{ lang._('AP groups') }}</a></li>
  <li><a href="#apply" data-toggle="tab" role="tab">{{ lang._('Compare & apply') }}</a></li>
  <li><a href="#jobs" data-toggle="tab" role="tab">{{ lang._('Apply history') }}</a></li>
 </ul>
 <div class="tab-content">
  <div class="tab-pane active" id="profiles">
   <p class="top-padding"><button id="policyNewProfile" class="btn btn-primary" type="button">{{ lang._('Create / import profile') }}</button> <button id="policyExport" class="btn btn-default" type="button">{{ lang._('Export library (secrets omitted)') }}</button></p>
   <section id="policyProfileImport" class="panel panel-default" hidden><div class="panel-heading">{{ lang._('Create from scratch or import an existing AP') }}</div><div class="panel-body">
    <div class="form-group"><label for="policyImportName">{{ lang._('Profile name') }}</label><input id="policyImportName" class="form-control" maxlength="80"></div>
    <div class="form-group"><label for="policyImportScope">{{ lang._('Area') }}</label><select id="policyImportScope" class="form-control"></select></div>
    <div class="form-group"><label for="policyImportAP">{{ lang._('Connected source') }}</label><select id="policyImportAP" class="form-control"></select></div>
    <p><label><input type="checkbox" id="policyImportSecrets"> {{ lang._('Import Wi-Fi credential ownership too (stored privately; never read back). Otherwise keep each AP’s existing credentials.') }}</label></p>
    <button id="policyInspectSource" class="btn btn-default" type="button">{{ lang._('Inspect source') }}</button>
    <button id="policyBlankProfile" class="btn btn-default" type="button">{{ lang._('Start blank') }}</button>
    <div id="policyImportEntries"></div>
    <button id="policyImportSave" class="btn btn-primary" type="button" disabled>{{ lang._('Create selected draft') }}</button>
   </div></section>
   <section id="policyProfileEditor" class="panel panel-default" hidden><div class="panel-heading">{{ lang._('Profile editor — selected fields are managed; unchecked fields stay on each AP') }}</div><div class="panel-body">
    <div class="form-group"><label for="policyProfileName">{{ lang._('Name') }}</label><input id="policyProfileName" class="form-control" maxlength="80"></div>
    <div class="form-group"><label for="policyProfileDescription">{{ lang._('Notes') }}</label><input id="policyProfileDescription" class="form-control" maxlength="512"></div>
    <p id="policyProfileScope" class="text-muted"></p><div id="policyEntryEditors"></div>
    <button id="policyAddEntry" class="btn btn-default" type="button">{{ lang._('Add target entry') }}</button>
    <button id="policySaveProfile" class="btn btn-primary" type="button">{{ lang._('Save draft profile') }}</button>
    <button id="policyCancelProfile" class="btn btn-default" type="button">{{ lang._('Close editor') }}</button>
   </div></section>
   <div id="policyProfileList"></div>
   <h4>{{ lang._('Compare / merge profiles') }}</h4>
   <div class="form-inline"><div class="form-group"><label for="policyCompareLeft">First profile</label><select id="policyCompareLeft" class="form-control"></select></div><div class="form-group"><label for="policyCompareRight">Second profile</label><select id="policyCompareRight" class="form-control"></select></div> <button id="policyCompareProfiles" class="btn btn-default" type="button">{{ lang._('Compare') }}</button></div>
   <div id="policyMergeRows"></div><div id="policyMergeControls" hidden><div class="form-group"><label for="policyMergeName">Merged profile name</label><input id="policyMergeName" class="form-control" placeholder="New merged profile name" maxlength="80"></div><button id="policyMergeSave" class="btn btn-primary" type="button">{{ lang._('Create merged draft after resolving conflicts') }}</button></div>
  </div>
  <div class="tab-pane" id="groups">
   <p class="top-padding"><button id="policyNewGroup" class="btn btn-primary" type="button">{{ lang._('Create AP group') }}</button> <a href="#profiles" data-toggle="tab">{{ lang._('Need a starting configuration? Create/import profiles from a connected AP first.') }}</a></p>
   <section id="policyGroupEditor" class="panel panel-default" hidden><div class="panel-heading">{{ lang._('Group membership and desired profiles') }}</div><div class="panel-body">
    <div class="form-group"><label for="policyGroupName">{{ lang._('Group name') }}</label><input id="policyGroupName" class="form-control" maxlength="80"></div>
    <div class="form-group"><label for="policyGroupDescription">{{ lang._('Notes') }}</label><input id="policyGroupDescription" class="form-control" maxlength="512"></div>
    <h4>{{ lang._('Profiles (no silent priority; conflicting ownership must be resolved)') }}</h4><div id="policyGroupProfiles"></div>
    <h4>{{ lang._('Members — one configuration group per AP') }}</h4><div id="policyGroupMembers"></div>
    <div class="form-group"><label for="policyCanary">{{ lang._('Canary AP (applied and verified before the others)') }}</label><select id="policyCanary" class="form-control"></select></div>
    <div id="policyMemberEditors"></div>
    <button id="policySaveGroup" class="btn btn-primary" type="button">{{ lang._('Save group (does not apply)') }}</button>
    <button id="policyCancelGroup" class="btn btn-default" type="button">{{ lang._('Close editor') }}</button>
   </div></section>
   <div id="policyGroupList"></div>
  </div>
  <div class="tab-pane" id="apply">
   <p class="top-padding"><label for="policyApplyGroup">{{ lang._('Group') }}</label> <select id="policyApplyGroup" class="form-control"></select></p>
   <button id="policyPreview" class="btn btn-primary" type="button">{{ lang._('Compare desired state with live APs') }}</button>
   <p><label><input id="policyShowMatched" type="checkbox"> {{ lang._('Include already-matching owned settings') }}</label></p>
   <div id="policyPlan"></div>
   <p><label><input id="policyReviewed" type="checkbox" disabled> {{ lang._('I reviewed the per-AP changes and possible interruption. Apply canary first; stop if validation fails.') }}</label></p>
   <button id="policyStart" type="button" class="btn btn-warning" disabled>{{ lang._('Apply reviewed plan sequentially') }}</button>
  </div>
  <div class="tab-pane" id="jobs"><p class="top-padding"><button id="policyRefresh" class="btn btn-default" type="button">{{ lang._('Refresh / reconcile status') }}</button></p><div id="policyJobList"></div></div>
 </div>
 <hr><p class="text-muted">{{ lang._('The private library and apply snapshots are stored on this firewall, with bounded root-only backups. They are not part of standard config.xml exports. Downloaded library exports omit secrets; keep private policy backups protected. Unsupported settings remain unmanaged; no package installation or automatic channel coordination occurs.') }}</p>
</div>
<script>
$(document).ready(function(){
 var catalog=null,profile=null,group=null,inspections={},plan=null,mergeRows=[],pollTimer=null,requestId=null;
 var scopes=['radio','wifi','roaming','network','firewall','system'];
 var scopeNames={radio:'Radios / band',wifi:'Wi-Fi networks',roaming:'Roaming',network:'Network / VLANs',firewall:'Firewall rules',system:'Other system settings'};
 var pkg={radio:'wireless',wifi:'wireless',roaming:'wireless',network:'network',firewall:'firewall',system:'system'};
 var kinds={radio:['radio'],wifi:['ssid'],roaming:['ssid'],network:['interface','device','bridge-vlan'],firewall:['rule'],system:['system']};
 var networkOptions={interface:['device','proto','delegate','ip6assign','metric','mtu'],device:['type','name','ports','ifname','vid','vlan_filtering','stp','igmp_snooping','mtu'],'bridge-vlan':['device','vlan','ports']};
 function node(tag,text,attrs){return $('<'+tag+'>',attrs||{}).text(text==null?'':String(text));}
 function targetLabel(selector){
  var band={'2g':'2.4 GHz','5g':'5 GHz','6g':'6 GHz',all:'All bands'};
  if(selector.kind==='radio')return (band[selector.band]||selector.band)+' radio · '+(selector.role||'choose mapping');
  if(selector.kind==='ssid')return selector.ssid+' · '+(band[selector.band]||selector.band);
  if(selector.kind==='bridge-vlan')return selector.device+' · VLAN '+selector.vlan;
  return selector.name||selector.kind;
 }
 function clone(value){return JSON.parse(JSON.stringify(value));}
 function id(){return crypto.randomUUID();}
 function status(message){$('#policyStatus').text(message);}
 function nameAP(uuid){var r=(catalog.inventory||[]).find(function(a){return a.router_uuid===uuid;});return r?r.label:uuid;}
 function nameProfile(uuid){var p=(catalog.profiles||[]).find(function(a){return a.id===uuid;});return p?p.name:uuid;}
 function button(label,fn,style){return node('button',label,{type:'button',class:'btn '+(style||'btn-default')+' btn-sm'}).on('click',fn);}
 function select(options,value){var e=$('<select>',{class:'form-control'});options.forEach(function(o){e.append(node('option',o.label==null?o.value:o.label,{value:o.value}));});if(value!=null&&options.some(function(o){return String(o.value)===String(value);}))e.val(value);else if(options.length)e.val(options[0].value);return e;}
 function fill(idSelector,options){var old=$(idSelector).val();$(idSelector).empty();options.forEach(function(o){$(idSelector).append(node('option',o.label,{value:o.value}));});if(options.some(function(o){return o.value===old;}))$(idSelector).val(old);}
 function call(action,data){return $.ajax({url:'/api/openwrtadmin/policy/request',type:'POST',contentType:'application/json',dataType:'json',timeout:185000,data:JSON.stringify({action:action,data:data||{}})}).then(function(r){if(!r||r.status!=='ok'){status((r&&r.message)||'Request failed.');return $.Deferred().reject(r).promise();}return r;},function(){status('Request disconnected or timed out. An apply is not cancelled by a browser failure. Refresh job status before retrying.');return $.Deferred().reject().promise();});}
 function tab(name){$('a[href="#'+name+'"][data-toggle="tab"]').first().tab('show');window.history.replaceState(null,'','#'+name);}
 function date(value){return value?new Date(value*1000).toLocaleString():'';}
 function valueText(v){return v===null?'Remove option':Array.isArray(v)?v.join(' '):typeof v==='object'?JSON.stringify(v):String(v);}
 function field(scope,key,value){var def=catalog.fields[scope][key],input;if(def[0]==='select')input=select(def[1].map(function(v){return {value:v};}),value);else input=$('<input>',{class:'form-control',type:def[0]==='secret'?'password':def[0]==='number'?'number':'text',autocomplete:def[0]==='secret'?'new-password':'off'}).val(Array.isArray(value)?value.join(' '):value===null||value==='__KEEP_SECRET__'?'':value||'');if(def[0]==='secret')input.attr('placeholder',value==='__KEEP_SECRET__'?'Stored privately — blank keeps it':'New secret; never read back');if(def[0]==='number'){input.attr('min',def[1][0]).attr('max',def[1][1]);}return input.attr('aria-label',key+' — '+def[2]);}
 function refresh(){return call('catalog').done(function(data){catalog=data;renderLists();var active=(data.jobs||[]).find(function(j){return ['queued','running'].indexOf(j.status)!==-1;});if(active)watch(active.id);});}
 function renderLists(){
  $('#policyProfileList').empty();
  var assigned=(catalog.profiles||[]).filter(function(p){return catalog.groups.some(function(g){return g.profiles.indexOf(p.id)!==-1;});});
  var unused=(catalog.profiles||[]).filter(function(p){return assigned.indexOf(p)===-1;});
  function profileCards(items,parent){scopes.forEach(function(scope){var ps=items.filter(function(p){return p.scope===scope;});if(!ps.length)return;node('h4',scopeNames[scope]).appendTo(parent);ps.forEach(function(p){var row=$('<div>',{class:'owa-policy-card'});node('strong',p.name).appendTo(row);node('span',p.entries.length+' targets · rev '+p.revision,{class:'text-muted'}).appendTo(row);button('Edit',function(){editProfile(p);}).appendTo(row);button('Delete',function(){if(window.confirm('Delete this draft profile? Referencing groups prevent deletion.'))call('delete',{id:p.id,revision:p.revision}).done(refresh);}).appendTo(row);var users=catalog.groups.filter(function(g){return g.profiles.indexOf(p.id)!==-1;}).map(function(g){return g.name;});node('p',users.length?'Used by: '+users.join(', '):'Unassigned draft — not part of a group.').appendTo(row);if(p.description)node('p',p.description,{class:'text-muted'}).appendTo(row);row.appendTo(parent);});});}
  profileCards(assigned,'#policyProfileList');
  if(unused.length){var drafts=$('<details>',{class:'owa-policy-entry'});node('summary','Unassigned drafts / source references ('+unused.length+')').appendTo(drafts);profileCards(unused,drafts);drafts.appendTo('#policyProfileList');}
  $('#policyGroupList').empty();(catalog.groups||[]).forEach(function(g){var row=$('<div>',{class:'owa-policy-card'});node('strong',g.name).appendTo(row);node('p',g.members.map(function(m){return nameAP(m.router_uuid);}).join(', ')+' · '+g.profiles.map(nameProfile).join(', ')).appendTo(row);button('Edit membership / mappings',function(){editGroup(g);}).appendTo(row);button('Compare live APs',function(){tab('apply');$('#policyApplyGroup').val(g.id);preview();}).appendTo(row);button('Delete group',function(){if(window.confirm('Delete this group? Existing AP configuration is not reverted or changed.'))call('delete',{id:g.id,revision:g.revision}).done(refresh);}).appendTo(row);row.appendTo('#policyGroupList');});
  var profiles=(catalog.profiles||[]).map(function(p){return {value:p.id,label:p.name+' · '+scopeNames[p.scope]};});fill('#policyCompareLeft',profiles);fill('#policyCompareRight',profiles);fill('#policyApplyGroup',(catalog.groups||[]).map(function(g){return {value:g.id,label:g.name};}));
  fill('#policyImportAP',[{value:'',label:'Choose a connected source AP'}].concat((catalog.inventory||[]).map(function(a){return {value:a.router_uuid,label:a.label};})));
  renderJobs();
 }
 function newEntry(scope){var kind=kinds[scope][0],selector={kind:kind};if(kind==='radio')Object.assign(selector,{band:'5g',role:'primary'});if(kind==='ssid')Object.assign(selector,{ssid:'',band:'all'});if(kind==='interface'||kind==='device'||kind==='rule')selector.name='';if(kind==='bridge-vlan')Object.assign(selector,{device:'br-lan',vlan:'100'});return {id:id(),selector:selector,values:{},create:false};}
 function editProfile(p){profile=clone(p);$('#policyProfileImport').prop('hidden',true);$('#policyProfileEditor').prop('hidden',false);$('#policyProfileName').val(p.name||'');$('#policyProfileDescription').val(p.description||'');$('#policyProfileScope').text(scopeNames[p.scope]+' — saving never applies to APs.');renderEntries();tab('profiles');}
 function gatherEntries(){var entries=[];$('#policyEntryEditors .owa-policy-entry').each(function(){var e=clone($(this).data('entry')),values={};$(this).find('.owa-policy-field').each(function(){if(!$(this).find('.owned').prop('checked'))return;var key=$(this).data('key'),input=$(this).find('.option-input'),v=input.val();if($(this).find('.remove-option').prop('checked'))v=null;else if(catalog.fields[profile.scope][key][0]==='secret'&&!v&&e.values[key]==='__KEEP_SECRET__')v='__KEEP_SECRET__';else if(catalog.fields[profile.scope][key][0]==='list')v=String(v||'').trim().split(/\s+/).filter(Boolean);values[key]=v;});e.values=values;entries.push(e);});profile.entries=entries;}
 function renderEntries(){
  $('#policyEntryEditors').empty();profile.entries.forEach(function(entry,index){var card=$('<div>',{class:'owa-policy-entry'}).data('entry',entry);node('h4','Target '+(index+1)).appendTo(card);
   var controls=$('<div>',{class:'form-inline'});var kind=select(kinds[profile.scope].map(function(k){return {value:k};}),entry.selector.kind).attr('aria-label','Target type');controls.append(node('label','Target type '),kind);
   kind.on('change',function(){gatherEntries();var replacement=newEntry(profile.scope);replacement.id=entry.id;replacement.selector.kind=kind.val();if(['interface','device','rule'].indexOf(kind.val())!==-1)replacement.selector.name='';if(kind.val()==='bridge-vlan')Object.assign(replacement.selector,{device:'br-lan',vlan:'100'});profile.entries[index]=replacement;renderEntries();});
   function selectorField(key,label,options){var el=options?select(options.map(function(v){return {value:v};}),entry.selector[key]||options[0]):$('<input>',{class:'form-control',type:'text'}).val(entry.selector[key]||'');el.attr('aria-label',label);el.on('input change',function(){entry.selector[key]=el.val();});controls.append(node('label',' '+label+' '),el);}
   if(entry.selector.kind==='radio'){selectorField('band','Band',['2g','5g','6g']);selectorField('role','Logical radio role');}
   if(entry.selector.kind==='ssid'){selectorField('ssid','Existing/new SSID');selectorField('band','Band',['all','2g','5g','6g']);}
   if(['interface','device','rule'].indexOf(entry.selector.kind)!==-1)selectorField('name',entry.selector.kind==='rule'?'Rule name':'Name');
   if(entry.selector.kind==='bridge-vlan'){selectorField('device','Bridge');selectorField('vlan','VLAN ID');}
   if(['wifi','network','firewall'].indexOf(profile.scope)!==-1){var create=$('<input>',{type:'checkbox'}).prop('checked',!!entry.create).on('change',function(){entry.create=create.prop('checked');});controls.append(node('label',' Create section when absent ').prepend(create));}
   controls.appendTo(card);if(entry.origin)node('p','Imported from '+nameAP(entry.origin.router_uuid)+' / '+entry.origin.section+'. This is an origin hint, not a cross-AP hardware mapping.',{class:'text-muted'}).appendTo(card);
   var fields=$('<div>',{class:'owa-policy-fields'});Object.keys(catalog.fields[profile.scope]).forEach(function(key){if(profile.scope==='network'&&networkOptions[entry.selector.kind].indexOf(key)===-1)return;var def=catalog.fields[profile.scope][key],has=Object.prototype.hasOwnProperty.call(entry.values,key),v=entry.values[key];var box=$('<div>',{class:'owa-policy-field'}).data('key',key);var owned=$('<input>',{type:'checkbox',class:'owned'}).prop('checked',has);box.append(node('label',' Manage '+key).prepend(owned));var input=field(profile.scope,key,v).addClass('option-input').prop('disabled',!has||v===null);box.append(input);var remove=$('<input>',{type:'checkbox',class:'remove-option'}).prop('checked',has&&v===null).prop('disabled',!has);box.append(node('label',' Delete option instead of setting a value').prepend(remove));node('div',def[2],{class:'help-block'}).appendTo(box);owned.on('change',function(){input.prop('disabled',!owned.prop('checked')||remove.prop('checked'));remove.prop('disabled',!owned.prop('checked'));});remove.on('change',function(){input.prop('disabled',remove.prop('checked')||!owned.prop('checked'));});box.appendTo(fields);});fields.appendTo(card);
   button('Remove entry from this draft',function(){gatherEntries();profile.entries.splice(index,1);renderEntries();}).appendTo(card);card.appendTo('#policyEntryEditors');
  });
 }
 $('#policyNewProfile').on('click',function(){profile=null;$('#policyProfileEditor').prop('hidden',true);$('#policyProfileImport').prop('hidden',false);$('#policyImportName').val('');$('#policyImportSecrets').prop('checked',false).closest('p').toggle($('#policyImportScope').val()==='wifi');$('#policyImportEntries').empty();$('#policyImportSave').prop('disabled',true);tab('profiles');});
 $('#policyInspectSource').on('click',function(){var source=$('#policyImportAP').val(),scope=$('#policyImportScope').val();if(!source){status('Choose a connected AP.');return;}status('Inspecting source read-only…');call('inspect',{router_uuid:source,scope:scope}).done(function(data){inspections[source]=data;$('#policyImportEntries').empty();data.entries.forEach(function(e){var check=$('<input>',{type:'checkbox',class:'import-entry'}).val(e.origin.section).prop('checked',true);var choice=node('label',targetLabel(e.selector),{class:'owa-import-choice'}).prepend(check);node('small','Manage: '+Object.keys(e.values).join(', ')).appendTo(choice);$('#policyImportEntries').append(choice);});$('#policyImportSave').prop('disabled',!data.entries.length);$('#policyImportSecrets').closest('p').toggle(scope==='wifi');status(data.entries.length+' importable target entries. Channels and identities are excluded; credentials are optional.');});});
 $('#policyImportAP,#policyImportScope').on('change',function(){$('#policyImportSecrets').prop('checked',false).closest('p').toggle($('#policyImportScope').val()==='wifi');$('#policyImportEntries').empty();$('#policyImportSave').prop('disabled',true);});
 $('#policyBlankProfile').on('click',function(){var scope=$('#policyImportScope').val();editProfile({name:$('#policyImportName').val(),scope:scope,entries:[newEntry(scope)]});});
 $('#policyImportSave').on('click',function(){call('import_profile',{router_uuid:$('#policyImportAP').val(),scope:$('#policyImportScope').val(),name:$('#policyImportName').val(),selection:$('.import-entry:checked').map(function(){return $(this).val();}).get(),include_secrets:$('#policyImportSecrets').prop('checked')}).done(function(data){refresh().done(function(){editProfile(data.profile);status('Imported draft created. Review owned fields; no AP was changed.');});});});
 $('#policyAddEntry').on('click',function(){gatherEntries();profile.entries.push(newEntry(profile.scope));renderEntries();});
 $('#policySaveProfile').on('click',function(){gatherEntries();profile.name=$('#policyProfileName').val();profile.description=$('#policyProfileDescription').val();call('save_profile',{profile:profile,revision:profile.revision||0}).done(function(data){profile=data.profile;refresh().done(function(){editProfile(data.profile);status('Profile saved. Compare before applying.');});});});
 $('#policyCancelProfile').on('click',function(){$('#policyProfileEditor').prop('hidden',true);profile=null;});
 $('#policyCompareProfiles').on('click',function(){call('compare',{left:$('#policyCompareLeft').val(),right:$('#policyCompareRight').val()}).done(function(data){mergeRows=data.rows;$('#policyMergeRows').empty();var table=$('<table>',{class:'table table-condensed owa-policy-table'});table.append($('<thead>').append($('<tr>').append(node('th','Target / option'),node('th','Left'),node('th','Right'),node('th','Conflict resolution'))));var body=$('<tbody>');data.rows.forEach(function(row){var tr=$('<tr>');tr.append(node('td',targetLabel(row.selector)+' / '+row.option),node('td',row.left_present?valueText(row.left):'Unmanaged'),node('td',row.right_present?valueText(row.right):'Unmanaged'));var choice=$('<td>');if(row.conflict)select([{value:'',label:'Resolve…'},{value:'left',label:'Use left'},{value:'right',label:'Use right'}],'').addClass('merge-choice').data('choice-key',row.key).appendTo(choice);else choice.text('No conflict');tr.append(choice);body.append(tr);});table.append(body).appendTo('#policyMergeRows');$('#policyMergeControls').prop('hidden',false);});});
 $('#policyMergeSave').on('click',function(){var choices={};$('.merge-choice').each(function(){choices[$(this).data('choice-key')]=$(this).val();});call('merge',{left:$('#policyCompareLeft').val(),right:$('#policyCompareRight').val(),name:$('#policyMergeName').val(),choices:choices}).done(function(data){refresh().done(function(){editProfile(data.profile);status('Merged draft created. Nothing applied.');});});});
 function editGroup(g){group=clone(g);$('#policyGroupEditor').prop('hidden',false);$('#policyGroupName').val(g.name||'');$('#policyGroupDescription').val(g.description||'');renderGroupControls();tab('groups');}
 function selectedProfiles(){return (group.profiles||[]).map(function(i){return catalog.profiles.find(function(p){return p.id===i;});}).filter(Boolean);}
 function renderGroupControls(){
  $('#policyGroupProfiles').empty();scopes.forEach(function(scope){var ps=catalog.profiles.filter(function(p){return p.scope===scope;});if(!ps.length)return;node('h5',scopeNames[scope]).appendTo('#policyGroupProfiles');ps.forEach(function(p){var c=$('<input>',{type:'checkbox'}).prop('checked',group.profiles.indexOf(p.id)!==-1).on('change',function(){if(c.prop('checked'))group.profiles.push(p.id);else group.profiles=group.profiles.filter(function(i){return i!==p.id;});renderMemberEditors();});$('#policyGroupProfiles').append(node('label',' '+p.name+' ').prepend(c));});});
  $('#policyGroupMembers').empty();catalog.inventory.forEach(function(ap){var other=ap.group&&ap.group.id!==group.id;var c=$('<input>',{type:'checkbox'}).prop('checked',group.members.some(function(m){return m.router_uuid===ap.router_uuid;})).prop('disabled',!!other).on('change',function(){if(c.prop('checked'))group.members.push({router_uuid:ap.router_uuid,bindings:{},overrides:[]});else group.members=group.members.filter(function(m){return m.router_uuid!==ap.router_uuid;});renderMemberEditors();});$('#policyGroupMembers').append(node('p',' '+ap.label+(other?' — already in '+ap.group.name:'')).prepend(c));});renderMemberEditors();
 }
 function renderMemberEditors(){
  var canary=$('#policyCanary').val()||(group.members[0]&&group.members[0].router_uuid);fill('#policyCanary',group.members.map(function(m){return {value:m.router_uuid,label:nameAP(m.router_uuid)};}));$('#policyCanary').val(canary);if(!$('#policyCanary').val()&&group.members.length)$('#policyCanary').val(group.members[0].router_uuid);
  $('#policyMemberEditors').empty();group.members.forEach(function(member){member.bindings=member.bindings||{};member.overrides=member.overrides||[];var box=$('<div>',{class:'owa-policy-entry'});node('h4',nameAP(member.router_uuid)+' — mappings and overrides').appendTo(box);button('Inspect target radios / sections',function(){status('Reading target capabilities…');call('inspect',{router_uuid:member.router_uuid,scope:'radio'}).done(function(data){inspections[member.router_uuid]=data;renderMemberEditors();status('Target inspected; choose mappings where a band is ambiguous.');});}).appendTo(box);
   selectedProfiles().forEach(function(p){p.entries.forEach(function(e){if(e.selector.kind!=='radio'&&!(e.selector.kind==='ssid'&&e.create))return;var inspect=inspections[member.router_uuid],radios=inspect?inspect.radios:[];var opts=[{value:'',label:'Automatic only if unique band or this exact source AP'}].concat(radios.filter(function(r){return e.selector.band==='all'||r.band===e.selector.band;}).map(function(r){return {value:r.section,label:r.section+' · '+r.band+' · channel '+r.channel+' · '+r.htmode};}));if(member.bindings[e.id]&&!opts.some(function(o){return o.value===member.bindings[e.id];}))opts.push({value:member.bindings[e.id],label:member.bindings[e.id]+' (probe to verify)'});node('label',p.name+' / '+(e.selector.role||e.selector.ssid||e.selector.band)).appendTo(box);select(opts,member.bindings[e.id]||'').attr('aria-label',p.name+' / '+(e.selector.role||e.selector.ssid||e.selector.band)).on('change',function(){if($(this).val())member.bindings[e.id]=$(this).val();else delete member.bindings[e.id];}).appendTo(box);});});
   var advanced=$('<details>',{class:'owa-policy-entry'});node('summary','Advanced: per-AP overrides ('+member.overrides.length+')').appendTo(advanced);advanced.appendTo(box);
   member.overrides.forEach(function(o,index){node('p',o.package+'.'+o.section+'.'+o.option+' = '+valueText(o.value)+' · '+scopeNames[o.scope]).append(button('Remove override',function(){member.overrides.splice(index,1);renderMemberEditors();})).appendTo(advanced);});
   var form=$('<div>',{class:'form-inline'}),scope=select(scopes.map(function(s){return {value:s,label:scopeNames[s]};}),'radio'),target=select([],''),key=select([],''),input=$('<span>'),remove=$('<input>',{type:'checkbox'});scope.attr('aria-label','Override area');target.attr('aria-label','Override target section');key.attr('aria-label','Override setting');form.append(scope,target,key,input,node('label',' Delete option ').prepend(remove));
   function optionChanged(){input.empty();if(key.val())input.append(field(scope.val(),key.val(),'').addClass('override-value'));}
   function targetChanged(){var options=Object.keys(catalog.fields[scope.val()]).filter(function(k){if(catalog.fields[scope.val()][k][0]==='secret')return false;if(scope.val()!=='network')return true;var t=target.find('option:selected').data('type');return networkOptions[t]&&networkOptions[t].indexOf(k)!==-1;});key.empty();options.forEach(function(k){key.append(node('option',k,{value:k}));});optionChanged();}
   function scopeChanged(){target.empty();var data=inspections[member.router_uuid],types={radio:['wifi-device'],wifi:['wifi-iface'],roaming:['wifi-iface'],network:['interface','device','bridge-vlan'],firewall:['rule'],system:['system']}[scope.val()];(data?data.targets:[]).filter(function(t){return t.package===pkg[scope.val()]&&types.indexOf(t.type)!==-1;}).forEach(function(t){target.append(node('option',t.section+' · '+t.label,{value:t.section}).data('type',t.type));});targetChanged();}
   scope.on('change',scopeChanged);target.on('change',targetChanged);key.on('change',optionChanged);scopeChanged();
   button('Add override',function(){if(!target.val()||!key.val()){status('Inspect this AP first, then select a section and option.');return;}var v=input.find('.override-value').val();if(remove.prop('checked'))v=null;else if(catalog.fields[scope.val()][key.val()][0]==='list')v=String(v||'').trim().split(/\s+/).filter(Boolean);member.overrides.push({package:pkg[scope.val()],section:target.val(),scope:scope.val(),option:key.val(),value:v});renderMemberEditors();}).appendTo(form);form.appendTo(advanced);box.appendTo('#policyMemberEditors');
  });
 }
 $('#policyNewGroup').on('click',function(){editGroup({name:'',profiles:[],members:[]});});
 $('#policySaveGroup').on('click',function(){group.name=$('#policyGroupName').val();group.description=$('#policyGroupDescription').val();var first=$('#policyCanary').val();group.members.sort(function(a,b){return a.router_uuid===first?-1:b.router_uuid===first?1:0;});call('save_group',{group:group,revision:group.revision||0}).done(function(data){group=data.group;refresh().done(function(){editGroup(data.group);status('Group saved; no AP changed. Compare live state next.');});});});
 $('#policyCancelGroup').on('click',function(){$('#policyGroupEditor').prop('hidden',true);group=null;});
 function renderPlan(){
  $('#policyPlan').empty();if(!plan)return;node('p',plan.changes+' planned operations · expires '+date(plan.expires_at)).appendTo('#policyPlan');(plan.targets||[]).forEach(function(t,index){var box=$('<div>',{class:'owa-policy-entry'});node('h4',(index===0?'Canary: ':'Then: ')+nameAP(t.router_uuid)+' · '+t.changes+' operations').appendTo(box);(t.warnings||[]).forEach(function(w){node('p',w,{class:'text-warning'}).appendTo(box);});var table=$('<table>',{class:'table table-condensed owa-policy-table'}),body=$('<tbody>');table.append($('<thead>').append($('<tr>').append(node('th','Setting'),node('th','Live'),node('th','Desired'),node('th','Owner / provenance'))));(t.evidence||[]).filter(function(r){return r.changed||$('#policyShowMatched').prop('checked');}).forEach(function(r){body.append($('<tr>').append(node('td',r.package+'.'+r.section+'.'+r.option),node('td',valueText(r.before)),node('td',valueText(r.after)),node('td',r.owners.join(' + '))));});table.append(body).appendTo(box);if(!t.changes)node('p','Already matches; verification will not commit or reload services.').appendTo(box);box.appendTo('#policyPlan');});
 }
 function preview(){plan=null;requestId=null;$('#policyStart,#policyReviewed').prop('disabled',true);$('#policyReviewed').prop('checked',false);status('Reading AP configurations and validating desired state…');call('preview',{group_id:$('#policyApplyGroup').val()}).done(function(data){plan=data;renderPlan();$('#policyReviewed').prop('disabled',false);status('Compare complete. No AP changed.');}).fail(function(data){$('#policyPlan').empty();(data&&data.errors||[]).forEach(function(e){node('p',nameAP(e.router_uuid)+': '+e.message,{class:'text-danger'}).appendTo('#policyPlan');});});}
 $('#policyPreview').on('click',preview);$('#policyShowMatched').on('change',renderPlan);$('#policyApplyGroup').on('change',function(){plan=null;$('#policyPlan').empty();$('#policyReviewed').prop('checked',false).prop('disabled',true);$('#policyStart').prop('disabled',true);});
 $('#policyReviewed').on('change',function(){$('#policyStart').prop('disabled',!plan||!$(this).prop('checked')||Date.now()/1000>=plan.expires_at);});
 $('#policyStart').on('click',function(){if(!plan||!$('#policyReviewed').prop('checked'))return;if(!window.confirm('Apply this reviewed plan canary first? Network/radio changes may interrupt service. Failed checks trigger native rollback and stop the group.'))return;$('#policyStart').prop('disabled',true);requestId=requestId||id();localStorage.setItem('owa-policy-request',JSON.stringify({plan_id:plan.plan_id,request_id:requestId}));call('start',{plan_id:plan.plan_id,request_id:requestId}).done(function(data){localStorage.removeItem('owa-policy-request');watch(data.job.id);tab('jobs');status('Durable job accepted. Closing this page does not cancel it.');});});
 function renderJobs(){
  $('#policyJobList').empty();(catalog.jobs||[]).forEach(function(j){var box=$('<div>',{class:'owa-policy-entry'});node('h4',(j.group_name||'Group')+' · '+j.status+' · '+date(j.created)).appendTo(box);node('p',j.message).appendTo(box);node('small','Job '+j.id).appendTo(box);var table=$('<table>',{class:'table table-condensed'});(j.aps||[]).forEach(function(a){table.append($('<tr>').append(node('td',nameAP(a.router_uuid)),node('td',a.phase),node('td',a.message||'')));});table.appendTo(box);button('Reconcile / refresh result',function(){call('job',{job_id:j.id}).done(function(data){updateJob(data.job);});}).appendTo(box);box.appendTo('#policyJobList');});
 }
 function updateJob(job){catalog.jobs=(catalog.jobs||[]).filter(function(j){return j.id!==job.id;});catalog.jobs.unshift(job);renderJobs();}
 function watch(jobId){window.clearTimeout(pollTimer);localStorage.setItem('owa-policy-job',jobId);pollTimer=window.setTimeout(function(){call('job',{job_id:jobId}).done(function(data){updateJob(data.job);if(['queued','running'].indexOf(data.job.status)!==-1)watch(jobId);else{localStorage.removeItem('owa-policy-job');status(data.job.message||data.job.status);}});},2000);}
 $('#policyRefresh').on('click',function(){var pending=localStorage.getItem('owa-policy-request');if(pending){try{var req=JSON.parse(pending);call('start',req).done(function(data){localStorage.removeItem('owa-policy-request');watch(data.job.id);});}catch(e){localStorage.removeItem('owa-policy-request');}}refresh();});
 $('#policyExport').on('click',function(){call('export').done(function(data){var blob=new Blob([JSON.stringify(data.library,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob);var a=document.createElement('a');a.href=url;a.download='openwrt-profile-library-redacted.json';a.click();URL.revokeObjectURL(url);status(data.warning);});});
 fill('#policyImportScope',scopes.map(function(s){return {value:s,label:scopeNames[s]};}));
 refresh().done(function(){var hash=window.location.hash.slice(1);if(['profiles','groups','apply','jobs'].indexOf(hash)!==-1)tab(hash);var job=localStorage.getItem('owa-policy-job');if(job)watch(job);});
});
</script>
