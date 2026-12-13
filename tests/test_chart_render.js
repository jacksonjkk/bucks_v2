// Exercise marker alignment and layer refreshes without a browser dependency.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');
const context = vm.createContext({ document: { addEventListener() {}, getElementById() { return {}; } } });
vm.runInContext(fs.readFileSync(path.join(root, 'web/indicator.js'), 'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(root, 'web/app.js'), 'utf8'), context);
vm.runInContext(`
  const testSeries = () => ({
    values: [], options: {}, markerValues: [],
    setData(v) { this.values = v; }, applyOptions(v) { this.options = v; },
    setMarkers(v) { this.markerValues = v; }, priceToCoordinate(v) { return 200-v*10; },
  });
  chart = { removeSeries() {}, timeScale: () => ({ timeToCoordinate: t => t/100 }) };
  candleSeries = testSeries();
  ema20Series = testSeries(); ema50Series = testSeries(); dailyEmaSeries = testSeries();
  indicatorAnnotations = new SMCAnnotations();
  indicatorAnnotations.attached({ chart, series: candleSeries, requestUpdate() {} });
  const testPayload = {
    first_epoch: 3600, last_epoch: 10800,
    overlays: { ema20: [1,2,3], ema50: [1,2,3], d1_ema: [1,1,1],
      structure: [{ start_epoch: 3600, epoch: 7200, price: 2, side: 'BUY', label: 'BOS' }] },
    context: { d1_pois: [{ top: 3, bottom: 2, type: 1, score: 4 }], liquidity: [{label: 'PDH', price: 4}] },
    markers: [{ epoch: 4500, closed_epoch: 9900, side: 'BUY', entry: 2, sl: 1, tp: 4, status: 'TP', raw_r: 2 }],
  };
  const testBars = [3600,7200,10800].map(time => ({time}));
  renderOverlays(testPayload, testBars);
  globalThis.observed = { times: candleSeries.markerValues.map(m=>m.time), emaTimes: ema20Series.values.map(v=>v.time) };
  renderOverlays(testPayload, testBars);
  globalThis.repeatCount = candleSeries.markerValues.length;
  indicatorLayers.signals = false;
  indicatorLayers.zones = false;
  renderOverlays(testPayload, testBars);
  globalThis.hidden = { markers: candleSeries.markerValues.length, plans: indicatorAnnotations.data.plans.length, zones: indicatorAnnotations.data.zones.length };
  indicatorLayers.signals = true; indicatorLayers.zones = true;
  renderOverlays(testPayload, testBars);
  let drawingCalls = 0;
  const drawingContext = new Proxy({ measureText: t=>({width:t.length*5}) }, {
    get(target,key) { return key in target ? target[key] : (...values)=> {
      if(values.some(v=>typeof v==='number' && !Number.isFinite(v))) throw Error('Invalid drawing coordinate');
      drawingCalls++;
    }; },
  });
  indicatorAnnotations.draw({ useMediaCoordinateSpace(fn) { fn({ context: drawingContext, mediaSize: { width: 400, height: 300 } }); } });
  testPayload.indicator = {
    configuration: {struct_mode:'CHoCH only'},
    zones: [{top:3,bottom:2,direction:1,label:'D1 FVG BUY'}],
    areas: [{top:3,bottom:2,direction:1,start:3600,end:7200,label:'D1 BUY AREA'}],
    previews: [{start:4500,end:9900,entry:3,sl:4,tp:1,side:'SELL',rr:2,status:'TP',raw_r:2,preview:true}],
    plans: [{start:3600,end:10800,entry:2,sl:1,tp:4,side:'BUY',rr:2,status:'OPEN'}],
    annotations: [{epoch:4500,side:1,kind:'turtle',anchor:1.5,price:1.6,text:'TS SWEPT'},
                  {epoch:9000,side:-1,kind:'cisd',anchor:3,price:3.2,text:'H1 CISD'}],
    levels: [{label:'Asia high',points:[{epoch:3600,price:1},{epoch:7200,price:1.5},{epoch:10800,price:1.5}]}],
    dashboard:[['Stage','PENDING']], week:[{epoch:9900,model:'CH',side:1,grade:'CH',raw_r:2}],
    week_count:1,week_total_r:2,safe_level:3,
  };
  indicatorLayers.signals=false;
  renderOverlays(testPayload,testBars);
  if(indicatorAnnotations.data.plans.length!==1 || !indicatorAnnotations.data.plans[0].preview) throw Error('Preview/strategy layers mixed');
  indicatorLayers.positions=false;
  renderOverlays(testPayload,testBars);
  if(indicatorAnnotations.data.plans.length) throw Error('Hidden positions remain');
  indicatorLayers.signals=true; indicatorLayers.positions=true;
  renderOverlays(testPayload,testBars);
  indicatorAnnotations.draw({ useMediaCoordinateSpace(fn) { fn({ context: drawingContext, mediaSize: { width: 500, height: 650 } }); } });
  globalThis.drawingCalls = drawingCalls;
`, context);
assert.deepEqual(Array.from(context.observed.times), [3600,7200]);
assert.deepEqual(Array.from(context.observed.emaTimes), [3600,7200,10800]);
assert.equal(context.repeatCount, 2);
assert.equal(context.hidden.markers, 0);
assert.equal(context.hidden.plans, 0);
assert.equal(context.hidden.zones, 0);
assert.ok(context.drawingCalls > 10);
for (const bad of ['undefined', 'null', 'NaN', 'Infinity']) {
  assert.equal(vm.runInContext(`chartPoint(${bad}, 1)`, context), null);
  assert.equal(vm.runInContext(`chartPoint(3600, ${bad})`, context), null);
}
assert.throws(() => vm.runInContext('chartCandles([{epoch:3600,open:null,high:2,low:1,close:1}])', context), /invalid open/);
assert.throws(() => vm.runInContext('chartCandles([{epoch:3600,open:1,high:2,low:1,close:1},{epoch:3600,open:1,high:2,low:1,close:1}])', context), /unique and increasing/);
if (process.argv[2]) {
  context.externalPayload = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  vm.runInContext(`
    const externalBars = chartCandles(externalPayload.candles);
    renderOverlays(externalPayload, externalBars);
    indicatorAnnotations.draw({ useMediaCoordinateSpace(fn) { fn({ context: drawingContext, mediaSize: { width: 1200, height: 700 } }); } });
  `, context);
}
console.log('PASS: candle alignment, repeat refresh, layer toggles, annotation drawing');
