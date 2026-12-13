const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const nodes = new Map();
const context = vm.createContext({document:{addEventListener(){},querySelectorAll(){return [];},getElementById(id){
  if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',hidden:false,disabled:false});return nodes.get(id);
}}, URLSearchParams, AbortController});
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/performance.js'),'utf8'),context);
context.rows = [
  {symbol:'frxEURUSD',pair:'EUR/USD',tracked:true,tp:3,raw_r:4},
  {symbol:'frxGBPUSD',pair:'GBP/USD',tracked:true,tp:1,raw_r:-1},
  {symbol:'frxEURGBP',pair:'EUR/GBP',tracked:false,tp:0,raw_r:null},
];
assert.equal(vm.runInContext("shownPairs(rows,'eur / usd',false,'raw_r',-1).length",context),1);
assert.equal(vm.runInContext("shownPairs(rows,'',false,'raw_r',-1).length",context),2);
assert.equal(vm.runInContext("shownPairs(rows,'',true,'raw_r',1).at(-1).raw_r",context),null);
assert.equal(vm.runInContext("shownPairs(rows,'',false,'raw_r',-1)[0].symbol",context),'frxEURUSD');
assert.equal(vm.runInContext("rText(null)",context),'—');
assert.equal(vm.runInContext("rText(0)",context),'0.00R');
assert.equal(vm.runInContext("percent(null)",context),'—');
assert.equal(vm.runInContext("csvCell('=SUM(A1)')",context),'"\'=SUM(A1)"');
assert.equal(vm.runInContext("csvCell(-2)",context),'"-2"');
assert.equal(vm.runInContext("html('<img src=x onerror=x>')",context),'&lt;img src=x onerror=x&gt;');
assert.equal(vm.runInContext("datePreset('week',new Date('2026-11-11T23:59:59Z')).join(',')",context),'2026-11-05,2026-11-11');
assert.equal(vm.runInContext("datePreset('yesterday',new Date('2026-11-01T00:01:00Z')).join(',')",context),'2026-10-31,2026-10-31');
assert.ok(vm.runInContext("csvContent(rows).includes('unpriced_closed')",context));
context.payload = {start:null,end:null,generated_at:'2026-11-11T14:43:00Z',tracked_pairs:2,supported_pairs:25,
  summary:{tp:4,sl:2,closed:7,other_closed:1,wins:5,losses:2,break_evens:0,win_rate:71.4,raw_r:3.5,open:1,pending:0,unpriced_closed:0},
  pairs:[{symbol:'frxEURUSD',pair:'EUR/USD',tracked:true,total:8,closed:7,open:1,tp:4,sl:2,other_closed:1,
    wins:5,losses:2,break_evens:0,win_rate:71.4,raw_r:3.5,max_drawdown_r:1,candle_count:100,fresh:true,last_candle_epoch:1794406500}]};
vm.runInContext('perf.data=payload;renderSummary();renderPairs();',context);
assert.ok(nodes.get('performanceSummary').innerHTML.includes('TP HITS'));
assert.ok(nodes.get('performanceSummary').innerHTML.includes('71.4%'));
assert.ok(nodes.get('performanceRows').innerHTML.includes('aria-label="4 TP, 2 SL, 1 other closed"'));
assert.ok(nodes.get('performanceRows').innerHTML.includes('EUR/USD'));
vm.runInContext("perf.query='USDJPY';renderPairs();",context);
assert.ok(nodes.get('performanceRows').innerHTML.includes('No matching pairs'));
console.log('PASS: pair search, sorting, unknown metrics, CSV safety, escaping and UTC date presets');
