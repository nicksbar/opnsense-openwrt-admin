from pathlib import Path
import subprocess, shutil, unittest
ROOT=Path(__file__).resolve().parents[1]
VIEW=ROOT/'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/diagnostics.volt'

class DiagnosticUI(unittest.TestCase):
    def test_download_only_uses_redacted_report_not_alias_map(self):
        page=VIEW.read_text()
        self.assertIn('report=r.report',page)
        self.assertIn('new Blob([JSON.stringify(report,null,2)]',page)
        self.assertNotIn('JSON.stringify(r,null,2)',page)
        self.assertIn(".text(JSON.stringify(report,null,2))",page)
        self.assertNotIn('.html(',page)
        self.assertIn('gaps are unobserved',page)
        self.assertIn('report=null;lock(true)',page)

    def test_fleet_scripts_syntax(self):
        if not shutil.which('node'):self.skipTest('Node not installed')
        subprocess.run(['python3',str(ROOT/'scripts/check_ui_scripts.py')],check=True,capture_output=True)

    def test_actual_fleet_paging_export_and_stale_responses(self):
        if not shutil.which('node'):self.skipTest('Node not installed')
        script = VIEW.read_text().split('<script>')[1].split('</script>')[0]
        harness = r"""
const vm=require('vm'),assert=require('assert');
const elements={},requests=[],downloads=[];
function el(selector){
 if(!elements[selector])elements[selector]={value:selector==='#fleetTerminal'?'all':selector==='#fleetLimit'?'20':'group',
  props:{checked:false},handlers:{},message:'',
  val(v){if(v===undefined)return this.value;this.value=v;return this;},
  prop(k,v){if(v===undefined)return this.props[k];this.props[k]=v;return this;},
  text(v){this.message=v;return this;},empty(){return this;},
  click(fn){this.handlers.click=fn;return this;},change(fn){this.handlers.change=fn;return this;},
  on(){return this;},addClass(){return this;},css(){return this;},appendTo(){return this;}};
 return elements[selector];
}
const document={createElement(){return {click(){downloads.push(this.download);}};}},window={};
function $(s){if(s===document)return {ready(fn){fn();}};return el(s);}
$.extend=Object.assign;
$.ajax=function(options){
 const request={data:JSON.parse(options.data),callbacks:{},
  then(){return this;},done(fn){this.callbacks.done=fn;return this;},
  fail(fn){this.callbacks.fail=fn;return this;},always(fn){this.callbacks.always=fn;return this;},
  resolve(r){this.callbacks.done(r);if(this.callbacks.always)this.callbacks.always();},
  reject(){this.callbacks.fail();if(this.callbacks.always)this.callbacks.always();}};
 requests.push(request);return request;
};
const blobs=[];
vm.runInNewContext(SCRIPT,{$,document,window,console,JSON,Number,Date,
 Blob:function(parts){blobs.push(parts.join(''));},
 URL:{createObjectURL(){return 'blob:synthetic';},revokeObjectURL(){}},
 setTimeout(){return 1;},clearTimeout(){}});
function click(id){el(id).handlers.click();}
function last(){return requests[requests.length-1];}
function page(cursor,next){return {status:'ok',jobs:[],cursor,next_cursor:next};}
click('#fleetRefresh');const first=last();
assert.deepEqual(first.data.data,{archived:false,terminal:'all',limit:20,cursor:null});
first.resolve(page('snapshot-first','snapshot-next'));
assert.equal(el('#fleetNext').props.disabled,false);
click('#fleetNext');assert.equal(last().data.data.cursor,'snapshot-next');
last().resolve(page('snapshot-next',null));
assert.equal(el('#fleetPrevious').props.disabled,false);
click('#fleetPrevious');assert.equal(last().data.data.cursor,'snapshot-first');
last().resolve(page('snapshot-first','snapshot-next'));
click('#fleetDownload');
assert.equal(last().data.action,'fleet_list');
assert.equal(last().data.data.export,true);
assert.equal(last().data.data.cursor,'snapshot-first');
last().resolve({status:'ok',report:{schema:1,collections:[{collection:'collection-1'}]},
 aliases:[{private:'DO_NOT_EXPORT'}],jobs:[{id:'DO_NOT_EXPORT'}]});
assert.equal(downloads.length,1);assert(!blobs[0].includes('DO_NOT_EXPORT'));
click('#fleetRefresh');const stale=last();
el('#fleetArchived').props.checked=true;
el('#fleetArchived,#fleetTerminal,#fleetLimit').handlers.change();
const current=last();assert.equal(current.data.data.archived,true);
assert.equal(current.data.data.cursor,null);
current.resolve(page('archive-first',null));
stale.resolve(page('wrong','wrong-next'));
assert.equal(el('#fleetNext').props.disabled,true);
click('#fleetDownload');last().reject();
assert.equal(downloads.length,1);
assert.equal(el('#fleetDownload').props.disabled,true);
assert(el('#fleetStatus').message.includes('failed or stale'));
click('#fleetRefresh');last().reject();
assert(el('#fleetStatus').message.includes('stale or unavailable'));
assert.equal(el('#fleetNext').props.disabled,true);
"""
        result = subprocess.run(['node', '-e', 'const SCRIPT=' + __import__('json').dumps(script) + ';\n' + harness],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
