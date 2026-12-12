"""Execute the real stats request lifecycle with an offline jQuery stub."""
import json, re, shutil, subprocess, unittest
from pathlib import Path

PAGE=Path(__file__).resolve().parents[1]/'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/stats.volt'

@unittest.skipUnless(shutil.which('node'), 'Node required for UI lifecycle fixture')
class StatsUI(unittest.TestCase):
 def test_request_order_validation_failure_and_form_filters(self):
  page=PAGE.read_text();fn=page[page.index('        function loadStats() {'):page.index('\n        $("#openwrtAdminStatsApply")')]
  fn=re.sub(r'{{.*?}}', 'translated', fn)
  code='''const assert=require('assert');let statsSequence=0, statsRequest, status='', rendered=0;
let filters={start_at:'2026-01-01',end_at:'2026-01-02',routers:['AP'],networks:['Home']};
let pending=[]; const statusLine={text:v=>status=v};const brokerBanner='';
function currentFilters(){return filters;}function openwrtAdminUpdateBrokerBanner(){}function renderStats(){rendered++;}
const $={ajax:o=>{assert.deepEqual(o.data,filters);assert(!o.contentType);let q={abort(){this.aborted=true;},done(f){this.success=f;return this;},fail(f){this.failure=f;return this;}};pending.push(q);return q;}};
'''+fn+'''
loadStats();loadStats();assert(pending[0].aborted);pending[0].success({status:'ok',rows:[]});assert.equal(rendered,0);
pending[1].success({status:'ok',rows:[]});assert.equal(rendered,1);
pending[1].success({status:'error'});assert.equal(rendered,1);
pending[1].failure({},'timeout');assert(status);
filters.start_at=filters.end_at;loadStats();assert.equal(pending.length,2);
'''
  subprocess.run(['node','-e',code],check=True,capture_output=True,text=True)
 def test_honest_history_summary_and_signal_gaps(self):
  s=PAGE.read_text();self.assertNotIn('spanGaps: true',s);self.assertIn('not a fleet client total',s);self.assertIn('formatDateTime(newest)',s)
