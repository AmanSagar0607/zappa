const test=require('node:test'),assert=require('node:assert/strict'),ts=require('typescript'),fs=require('node:fs');
const code=ts.transpileModule(fs.readFileSync(__dirname+'/forward.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
let session={userId:'owner',getToken:async()=>'verified-token'};
const exportsObject={};new Function('require','exports',code)(()=>({auth:async()=>session}),exportsObject);
const request=(body,origin='https://www.zappa.in')=>new Request('https://www.zappa.in/api/admin/launch/settings',{method:'PATCH',headers:{origin,'content-type':'application/json'},body});
test('launch writes reject cross-origin, anonymous, invalid and oversized input',async()=>{
  assert.equal((await exportsObject.forward(request('{}','https://evil.example'),'settings',true)).status,403);
  session={userId:null};assert.equal((await exportsObject.forward(request('{}'),'settings',true)).status,401);
  session={userId:'owner',getToken:async()=>'verified-token'};
  const old=process.env.BACKEND_URL;process.env.BACKEND_URL='https://backend.example';
  try {assert.equal((await exportsObject.forward(request('{"waitlist_enabled":"false"}'),'settings',true)).status,422);assert.equal((await exportsObject.forward(request('x'.repeat(1025)),'settings',true)).status,413);}finally{if(old===undefined)delete process.env.BACKEND_URL;else process.env.BACKEND_URL=old;}
});
test('valid write forwards only the signed session and preserves backend 403',async()=>{
  const oldFetch=global.fetch,oldBackend=process.env.BACKEND_URL;process.env.BACKEND_URL='https://backend.example';
  global.fetch=async(url,options)=>{assert.equal(String(url),'https://backend.example/api/admin/launch/settings');assert.equal(options.headers.authorization,'Bearer verified-token');assert.equal(options.cache,'no-store');assert.equal(options.method,'PATCH');return Response.json({detail:'Administrator access required'},{status:403});};
  try{assert.equal((await exportsObject.forward(request('{"waitlist_enabled":false}'),'settings',true)).status,403);}finally{global.fetch=oldFetch;if(oldBackend===undefined)delete process.env.BACKEND_URL;else process.env.BACKEND_URL=oldBackend;}
});

test('business identity accepts a pending address and bounds exact public fields',async()=>{
  const oldFetch=global.fetch,oldBackend=process.env.BACKEND_URL;process.env.BACKEND_URL='https://backend.example';
  const identity={brand_name:'Zappa',legal_operator:'Aman Sagar',postal_address:'',privacy_email:'hello@zappa.in',support_email:'support@zappa.in'};
  let calls=0;
  global.fetch=async(url,options)=>{calls++;assert.equal(String(url),'https://backend.example/api/admin/launch/business');assert.equal(options.headers.authorization,'Bearer verified-token');assert.deepEqual(JSON.parse(options.body),identity);return Response.json(identity);};
  try {
    assert.equal((await exportsObject.forward(request(JSON.stringify(identity)),'business',true)).status,200);
    for(const bad of [{...identity,owner_inbox:'private@example.com'},{...identity,brand_name:''},{...identity,privacy_email:'invalid'},{...identity,postal_address:'a'.repeat(1001)},{...identity,support_email:'support@zappa.in\nBcc: other@example.com'}]) assert.equal((await exportsObject.forward(request(JSON.stringify(bad)),'business',true)).status,422);
    assert.equal((await exportsObject.forward(request('x'.repeat(4097)),'business',true)).status,413);
    assert.equal(calls,1);
  } finally {global.fetch=oldFetch;if(oldBackend===undefined)delete process.env.BACKEND_URL;else process.env.BACKEND_URL=oldBackend;}
});
