<ul class="nav nav-tabs" role="tablist">
 <li class="active"><a href="#ap-logs" data-toggle="tab" role="tab">{{ lang._('AP logs') }}</a></li>
 <li><a href="#plugin-logs" data-toggle="tab" role="tab">{{ lang._('Plugin logs') }}</a></li>
</ul>
<div class="tab-content content-box">
 <div id="ap-logs" class="tab-pane active" role="tabpanel">
  <div class="col-sm-12">
   <p class="text-muted">{{ lang._('Received times are firewall times. Hostname and severity are AP-reported, not authenticated identity. Older records have unknown severity. Categories are hints, not diagnoses. Pages exclude new arrivals until refreshed; retention can remove older events.') }}</p>
   <div class="form-inline" id="ap-log-filters">
    <label for="ap-log-router">{{ lang._('AP') }}</label>
    <select id="ap-log-router" class="form-control ap-log-filter"><option value="all">{{ lang._('All APs') }}</option></select>
    <label for="ap-log-category">{{ lang._('Category') }}</label>
    <select id="ap-log-category" class="form-control ap-log-filter">
     <option value="all">{{ lang._('All categories') }}</option><option value="wifi_driver">Wi-Fi driver</option><option value="memory">Memory / OOM</option><option value="dfs">DFS</option><option value="uplink">Uplink</option><option value="authentication">Authentication</option><option value="boot">Boot / reboot</option><option value="other">Other</option>
    </select>
    <label for="ap-log-severity">{{ lang._('Severity (exact)') }}</label>
    <select id="ap-log-severity" class="form-control ap-log-filter">
     <option value="all">{{ lang._('All severities') }}</option><option value="0">Emergency</option><option value="1">Alert</option><option value="2">Critical</option><option value="3">Error</option><option value="4">Warning</option><option value="5">Notice</option><option value="6">Informational</option><option value="7">Debug</option><option value="unknown">Unknown (older records)</option>
    </select>
    <label for="ap-log-history">{{ lang._('History') }}</label>
    <select id="ap-log-history" class="form-control ap-log-filter"><option value="all">{{ lang._('All retained') }}</option><option value="day">{{ lang._('Last day') }}</option><option value="week">{{ lang._('Last week') }}</option><option value="custom">{{ lang._('Custom range') }}</option></select>
    <span id="ap-log-range" hidden>
     <label for="ap-log-from">{{ lang._('From (local time)') }}</label><input id="ap-log-from" type="datetime-local" class="form-control">
     <label for="ap-log-to">{{ lang._('To (local time)') }}</label><input id="ap-log-to" type="datetime-local" class="form-control">
    </span>
    <button id="ap-log-apply" type="button" class="btn btn-default">{{ lang._('Apply / refresh') }}</button>
    <button id="ap-log-reset" type="button" class="btn btn-default">{{ lang._('Reset filters') }}</button>
    <a href="/ui/openwrtadmin/general#centralized-ap-logging">{{ lang._('Collector settings') }}</a>
   </div>
   <p id="ap-log-status" role="status" aria-live="polite"></p>
   <table id="grid-ap-log" class="table table-condensed table-hover table-striped">
    <thead><tr>
     <th data-column-id="id" data-identifier="true" data-visible="false" data-type="numeric">ID</th>
     <th data-column-id="received_at" data-formatter="receipt">{{ lang._('Received') }}</th>
     <th data-column-id="router_uuid" data-formatter="ap">{{ lang._('AP') }}</th>
     <th data-column-id="peer_ip" data-formatter="text">{{ lang._('Source IP') }}</th>
     <th data-column-id="hostname" data-formatter="text" data-visible="false">{{ lang._('Reported hostname') }}</th>
     <th data-column-id="severity_label" data-formatter="text">{{ lang._('Severity') }}</th>
     <th data-column-id="category" data-formatter="text">{{ lang._('Category') }}</th>
     <th data-column-id="message" data-formatter="text">{{ lang._('Message') }}</th>
    </tr></thead><tbody></tbody>
   </table>
  </div>
 </div>
 <div id="plugin-logs" class="tab-pane" role="tabpanel">
  <p class="text-muted">{{ lang._('Plugin service logs use the native OPNsense log viewer and system retention. AP history uses the collector limits configured in Settings.') }}</p>
  {{ partial("OPNsense/Diagnostics/log") }}
 </div>
</div>
<script>
$(document).ready(function() {
 var labels={}, snapshot=0, signature=null, from=0, to=0;
 var gridReady=false;
 $(document).on('ajaxError.apLogs',function(event,xhr,settings){
  if(settings.url && settings.url.indexOf('/api/openwrtadmin/logging/search')!==-1)
   $('#ap-log-status').text('Log query failed. Displayed rows are stale; check connectivity and refresh before relying on this view.');
 });
 function text(value) { return $('<span>').css({'white-space':'pre-wrap','overflow-wrap':'anywhere'}).text(value == null ? '' : String(value))[0]; }
 function bounds() {
  var history=$('#ap-log-history').val();
  $('#ap-log-range').prop('hidden',history!=='custom');
  from=0;to=0;
  if (history==='day'||history==='week') from=Math.floor(Date.now()/1000)-(history==='day'?86400:604800);
  if (history==='custom') {
   var a=$('#ap-log-from').val(), b=$('#ap-log-to').val();
   from=a?Math.floor(new Date(a).getTime()/1000):0;to=b?Math.floor(new Date(b).getTime()/1000):0;
   if (!Number.isFinite(from)||!Number.isFinite(to)||from<0||to<0||(to&&from>to)) { $('#ap-log-status').text('Invalid time range.');return false; }
  }
  return true;
 }
 function reload() { if(!bounds())return; snapshot=0;signature=null; if(gridReady) $('#grid-ap-log').bootgrid('reload'); }
 $.ajax({url:'/api/openwrtadmin/logging/status',type:'POST',dataType:'json'}).done(function(data){
  if(!data||data.status!=='ok') { $('#ap-log-status').text('AP inventory unavailable; all retained logs remain searchable.');return; }
  (data.routers||[]).forEach(function(r){labels[r.router_uuid]=r.label;$('#ap-log-router').append($('<option>').val(r.router_uuid).text(r.label));});
 }).always(function(){
  var requested=new URLSearchParams(window.location.search).get('ap');
  if(requested && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(requested)) {
   if(!labels[requested]) $('#ap-log-router').append($('<option>').val(requested).text(requested+' (historical AP)'));
   $('#ap-log-router').val(requested);
  }
  $('#grid-ap-log').UIBootgrid({search:'/api/openwrtadmin/logging/search',options:{
   sorting:false,rowSelect:false,selection:false,rowCount:[25,50,100,200],
   formatters:{
    text:function(column,row){return text(row[column.id]);},
    receipt:function(column,row){return text(new Date(row.received_at*1000).toLocaleString());},
    ap:function(column,row){return text(labels[row.router_uuid]||row.router_uuid);}
   },
   requestHandler:function(request){
    request.router_uuid=$('#ap-log-router').val()||'all';request.category=$('#ap-log-category').val();
    request.severity=$('#ap-log-severity').val();request.validFrom=from;request.validTo=to;
    var key=JSON.stringify([request.router_uuid,request.category,request.severity,from,to,request.searchPhrase||'',request.rowCount]);
    if(key!==signature) {snapshot=0;signature=key;request.current=1;}
    request.snapshot=snapshot;return request;
   },
   responseHandler:function(response){
    if(!response||response.status!=='ok') {
     $('#ap-log-status').text((response&&response.message)||'AP logs unavailable.');
     return {rows:[],total:0,current:1,rowCount:25};
    }
    var q=response.query||{};
    var key=JSON.stringify([q.router_uuid||'all',q.category||'all',q.severity,q.valid_from,q.valid_to,q.search_phrase,q.row_count]);
    if(key===signature) snapshot=response.snapshot;
    $('#ap-log-status').text(response.total+' matching events. Search matches literal message text, reported hostname or source IP.');
    return response;
   }
  }});
  gridReady=true;
  // Native refresh handler runs in bubble phase; clear the snapshot first.
  var refreshButton=document.getElementById('grid-ap-log-refresh-button');
  if(refreshButton) refreshButton.addEventListener('click',function(){snapshot=0;signature=null;bounds();},true);
 });
 $('.ap-log-filter').on('change',reload);
 $('#ap-log-apply').on('click',reload);
 $('#ap-log-reset').on('click',function(){
  $('.ap-log-filter').val('all');$('#ap-log-from,#ap-log-to').val('');
  snapshot=0;signature=null;bounds();
  if(gridReady && $('#grid-ap-log').bootgrid('getSearchPhrase')) {
   $('#grid-ap-log-search-field').val('').trigger('keyup');
  } else reload();
 });
 $('a[data-toggle="tab"]').on('shown.bs.tab',function(){ $(window).trigger('resize'); });
});
</script>
