{{ partial("OPNsense/OpenWrtAdmin/_js_utils") }}
<script>
$(document).ready(function(){
 var grid="#{{ formGridRouter['table_id'] }}",dialog="#{{ formGridRouter['edit_dialog_id'] }}";
 function text(value){return $('<span>').text(value==null?'':String(value))[0];}
 $(grid+' thead tr').find('th[data-column-id="commands"]').before($('<th>').attr('data-column-id','policy_group').attr('data-formatter','text').text('Configuration group'));
 $(grid).UIBootgrid({
  search:'/api/openwrtadmin/settings/search_router/',get:'/api/openwrtadmin/settings/get_router/',
  set:'/api/openwrtadmin/settings/set_router/',add:'/api/openwrtadmin/settings/add_router/',del:'/api/openwrtadmin/settings/del_router/',
  commands:{
   configuration:{title:'Manage configuration',classname:'fa fa-fw fa-sliders',sequence:40,method:function(){window.location.href='/ui/openwrtadmin/configuration#groups';}},
   openui:{title:'Open AP admin UI',classname:'fa fa-fw fa-external-link',sequence:50,method:function(event){
    var id=$(event.currentTarget).data('row-id');var data=$(grid).bootgrid('getCurrentRows').find(function(r){return r.uuid===id;});
    if(data&&/^[a-zA-Z0-9.:-]+$/.test(data.address))window.open('http://'+data.address+'/cgi-bin/luci/admin','_blank','noopener');
   }}
  },options:{selection:true,multiSelect:true,rowSelect:true,formatters:{text:function(column,row){return text(row[column.id]);}}}
 });
 // Native default cells are HTML-capable: make inventory/runtime values text-only.
 var instance=$(grid).data('UIBootgrid');
 if(instance&&instance.table)instance.table.getColumns().forEach(function(c){if(c.getField()!=='commands')c.updateDefinition({formatter:'plaintext'});});
 function selected(){return $(grid).bootgrid('getSelectedRows')||[];}
 function buttons(){$('#inventoryActions button').prop('disabled',!selected().length);}
 $(grid).on('loaded.rs.jquery.bootgrid selected.rs.jquery.bootgrid deselected.rs.jquery.bootgrid',buttons);
 $('#inventoryActions button').on('click',function(){
  var action=$(this).data('action');if(!selected().length)return;
  if(!window.confirm('Run '+action+' on the selected APs? Reboot/radio actions interrupt clients. Configuration applies are managed separately.'))return;
  $('#inventoryActions button').prop('disabled',true);
  ajaxCall('/api/openwrtadmin/service/bulk_action/',{action:action,routers:selected()},function(data){
   $('#inventoryResult').text(data.message||((data.successful||0)+' succeeded; '+(data.failed||0)+' failed.'));
   buttons();$(grid).bootgrid('reload');
  });
 });
 $(document).on('shown.bs.modal',dialog,function(){
  ['status','version','hardware'].forEach(function(k){$('#router\\.'+k).closest('.form-group,tr').hide();});
  var target=$('#select_router\\.ssh_key_ref');
  if(target.length&&!$('#inventoryCopyKey').length)$('<button>',{type:'button',id:'inventoryCopyKey',class:'btn btn-default btn-xs',text:'Copy selected public key'}).appendTo(target).on('click',function(){
   ajaxCall('/api/openwrtadmin/settings/get_ssh_public_key/',{ref:$('#router\\.ssh_key_ref').val()},function(data){if(data.status==='ok')openwrtAdminCopyToClipboard(data.public_key);});
  });
 });
 openwrtAdminUpdateBrokerBanner('#openwrtAdminBrokerBanner');buttons();
 window.setInterval(function(){if(!$(dialog).is(':visible'))$(grid).bootgrid('reload');},60000);
});
</script>
<div class="content-box">
 <div id="openwrtAdminBrokerBanner" class="alert alert-warning hidden"></div>
 <p>{{ lang._('Inventory stores connection details and labels only. Use Configuration for reusable profiles, AP groups, comparisons and guarded applies. Adding or editing an AP never copies another AP’s configuration.') }}</p>
 <p><a class="btn btn-primary" href="/ui/openwrtadmin/configuration">{{ lang._('Profiles, groups & apply') }}</a></p>
 {{ partial('layout_partials/base_bootgrid_table', formGridRouter + {'command_width':'150'}) }}
 <div id="inventoryActions" class="btn-group">
  <button type="button" class="btn btn-warning" data-action="reboot" disabled>{{ lang._('Reboot selected') }}</button>
  <button type="button" class="btn btn-default" data-action="radios_on" disabled>{{ lang._('Radios on') }}</button>
  <button type="button" class="btn btn-default" data-action="radios_off" disabled>{{ lang._('Radios off') }}</button>
 </div>
 <p id="inventoryResult" role="status" aria-live="polite"></p>
</div>
{{ partial("layout_partials/base_dialog", ['fields':formDialogRouter,'id':formGridRouter['edit_dialog_id'],'label':lang._('AP connection details')]) }}
{{ partial("OPNsense/OpenWrtAdmin/_logging_plan", ['logging_mode':'routers']) }}

{{ partial("OPNsense/OpenWrtAdmin/_ssh_trust") }}
