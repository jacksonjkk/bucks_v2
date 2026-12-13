const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');
const nodes = new Map();
const context = vm.createContext({ document: {
  addEventListener() {}, getElementById(id) { if (!nodes.has(id)) nodes.set(id, {}); return nodes.get(id); },
} });
vm.runInContext(fs.readFileSync(path.join(root, 'web/indicator.js'), 'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(root, 'web/app.js'), 'utf8'), context);
vm.runInContext(`
  const instances = [], requests = [];
  globalThis.LightweightCharts = { createChart() {
    const instance = { removed: false, series: [], visibleRange: null,
      remove() { this.removed = true; },
      timeScale() { return { setVisibleRange: range => { this.visibleRange = range; } }; },
      addCandlestickSeries() { return this.addLineSeries(); },
      addLineSeries() {
        const series = { setData(v) { this.data = v; }, applyOptions(v) { this.options = v; },
          setMarkers(v) { this.markers = v; }, attachPrimitive() {} };
        this.series.push(series); return series;
      },
    };
    instances.push(instance); return instance;
  } };
  api = path => new Promise(resolve => requests.push({path, resolve}));
  renderOverlays = () => {};
  renderChartMeta = () => {};
  renderStatus = () => {}; renderStats = () => {}; renderSignals = () => {};
  const payloadFor = (symbol, timeframe='M15') => ({ symbol, timeframe, last_epoch:1800,
    candles:[{epoch:900,open:1,high:2,low:.5,close:1.5},{epoch:1800,open:1.5,high:2,low:1,close:1.8}] });
  globalThis.switchTest = (async () => {
    state.symbol = 'frxEURUSD';
    const first = loadChart(); requests.at(-1).resolve(payloadFor(state.symbol)); await first;
    if(instances.length!==1) throw Error('Initial chart missing');
    state.symbol = 'frxGBPJPY';
    const second = loadChart(); requests.at(-1).resolve(payloadFor(state.symbol)); await second;
    if(instances.length!==2 || !instances[0].removed) throw Error('Pair switch retained previous price scale');
    if(candleSeries.options.priceFormat.precision!==3) throw Error('JPY precision not applied');
    const refresh = loadChart(); requests.at(-1).resolve(payloadFor(state.symbol)); await refresh;
    if(instances.length!==2) throw Error('Same-pair refresh recreated chart');
    state.chartTf='H1';
    const hourly=loadChart(); requests.at(-1).resolve(payloadFor(state.symbol,'H1')); await hourly;
    if(instances.length!==3 || !instances[1].removed) throw Error('Timeframe switch retained previous timeline');
    state.symbol='frxEURUSD';
    const older=loadChart(), olderRequest=requests.at(-1);
    state.symbol='frxGBPUSD';
    const newer=loadChart(), newerRequest=requests.at(-1);
    newerRequest.resolve(payloadFor('frxGBPUSD','H1')); await newer;
    olderRequest.resolve(payloadFor('frxEURUSD','H1')); await older;
    if(state.chart.symbol!=='frxGBPUSD' || instances.length!==4) throw Error('Stale response replaced selected pair');
    const staleSignals=loadSignals(), staleRequest=requests.at(-1);
    state.symbol='frxEURUSD';
    staleRequest.resolve({signals:[{symbol:'frxGBPUSD'}],stats:{}}); await staleSignals;
    if(state.signals.some(s=>s.symbol==='frxGBPUSD')) throw Error('Stale signals replaced selected pair');
    return true;
  })();
`, context);
context.switchTest.then(result => {
  assert.equal(result, true);
  console.log('PASS: pair/timeframe switching, same-pair refresh, stale chart and signal responses');
}).catch(error => { console.error(error); process.exitCode = 1; });
