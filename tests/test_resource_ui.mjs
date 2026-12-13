import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
const source = readFileSync(new URL('../src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/stats.volt', import.meta.url), 'utf8');
const helpers = source.split('// Resource helpers: pure data transforms, exercised with synthetic fixtures.')[1].split('// End pure resource helpers.')[0];
const {resourceDatasets, resourceSummary} = Function('colorForIndex', helpers + ';return {resourceDatasets,resourceSummary};')(() => 'fixture-color');
function row(hour, memory, count=1) {
    return {router_uuid:'ap-a',hour_bucket:`2026-12-01T${hour}:00:00+00:00`,last_sample:`2026-12-01T${hour}:10:00+00:00`,
        samples:count,reachable_samples:count,warning_samples:1,critical_samples:0,uptime_resets:0,
        metrics:memory===null?{}:{available_pct:{min:memory/2,mean:memory,max:memory*2,count},
            available_bytes:{min:1048576,mean:2097152,max:3145728,count}}};
}
test('Resource chart preserves zeros, gaps, unavailable values and honest extrema',()=>{
    const rows=[row('10',0),row('12',20),row('13',null)];
    const datasets=resourceDatasets(rows,[{router_uuid:'ap-a',label:'Synthetic AP'}],'available_pct');
    assert.equal(datasets[0].data[0].y,0);
    assert.equal(datasets[0].data[1].y,null); // explicit missing hour
    assert.equal(datasets[0].data.at(-1).y,null); // unsupported sample
    assert.equal(datasets[1].data[2].y,10);
    assert.equal(datasets[0].spanGaps,false);
    assert.equal(datasets[0].tension,0);
    assert.equal(datasets[0].label,'Synthetic AP mean');
    assert.equal(resourceDatasets([row('10',20)],[],'available_bytes')[1].data[0].y,1);
});
test('Summary uses sample-weighted means and retains minima rather than averaging averages',()=>{
    const summary=resourceSummary([row('10',10,3),row('11',30,1),row('12',null,1)])['ap-a'];
    assert.equal(summary.sum/summary.known,15);
    assert.equal(summary.minimum,5);
    assert.equal(summary.minimumBytes,1048576);
    assert.equal(summary.known,4);
    assert.equal(summary.samples,5);
    assert.deepEqual(resourceSummary([]),{});
});
test('All retained resource metrics are visible without a selector',()=>{
    for (const metric of ['available_pct','available_bytes','load_1m','root_used_pct','free_bytes','cached_bytes','buffered_bytes','slab_bytes','total_bytes']) {
        assert.ok(source.includes('id="resource_'+metric+'"'));
    }
    assert.ok(!source.includes('id="openwrtAdminResourceMetric"'));
    assert.ok(source.indexOf('id="openwrtAdminResourceSummary"') < source.indexOf('id="resource_available_pct"'));
});
test('Fine resolution breaks gaps instead of connecting missing polls',()=>{
    const a=row('10',20), b=row('10',30);
    a.resolution_seconds=300;
    b.hour_bucket='2026-12-01T10:10:00+00:00'; b.resolution_seconds=300;
    const data=resourceDatasets([a,b],[],'available_pct')[0].data;
    assert.equal(data.length,3); assert.equal(data[1].y,null);
});
