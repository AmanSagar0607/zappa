const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const fs = require('node:fs');
const vm = require('node:vm');
const { NextRequest, NextResponse } = require('next/server');
const compiled = ts.transpileModule(fs.readFileSync('proxy.ts','utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function load(userId, enabled, fail=false) {
  let protections=0;
  const output={};
  const auth=Object.assign(async()=>({userId}),{protect:async()=>{protections++;}});
  vm.runInNewContext(compiled,{exports:output,process:{env:{BACKEND_URL:'https://backend.example'}},console,URL,AbortSignal,fetch:async()=>{if(fail)throw Error();return Response.json({waitlist_enabled:enabled});},require:name=>{
    if(name==='next/server')return {NextResponse};
    if(name==='./lib/clerk-config')return {clerkConfigured:true};
    if(name.endsWith('/next-crawler'))return {createNextCrawlerProxy:()=>()=>false};
    if(name==='@clerk/nextjs/server')return {clerkMiddleware:cb=>async r=>(await cb(auth,r))||NextResponse.next()};
    throw Error(name);
  }});
  return {run:path=>output.default(new NextRequest('https://www.zappa.in'+path),{}),protections:()=>protections};
}
test('waitlist gates anonymous public, signup and dashboard requests',async()=>{
  const gate=load(null,true);
  for(const path of ['/','/pricing','/docs','/sign-up','/dashboard/home']) {
    const result=await gate.run(path);assert.equal(result.status,307);assert.equal(new URL(result.headers.get('location')).pathname,'/waitlist');
  }
});
test('verified customers retain normal site and dashboard access',async()=>{
  const gate=load('user_customer',true);
  for(const path of ['/','/dashboard/home','/admin'])assert.equal((await gate.run(path)).headers.get('x-middleware-next'),'1');
  assert.equal(gate.protections(),2);
});
test('waitlist, login, APIs and static assets avoid redirect loops',async()=>{
  const gate=load(null,true);
  for(const path of ['/waitlist','/sign-in','/sign-in/factor-one','/api/waitlist','/logo.svg'])assert.equal((await gate.run(path)).headers.get('x-middleware-next'),'1',path);
});
test('production mode and a config outage leave public pages available',async()=>{
  for(const gate of [load(null,false),load(null,true,true)])assert.equal((await gate.run('/')).headers.get('x-middleware-next'),'1');
});

test('email preferences, invitation landing and support remain reachable during waitlist mode',async()=>{
  const gate=load(null,true);
  for(const path of ['/waitlist/preferences?token=test','/early-access?token=test','/support','/api/support','/api/waitlist/invitation?token=test','/api/waitlist/unsubscribe?token=test']) {
    assert.equal((await gate.run(path)).headers.get('x-middleware-next'),'1',path);
  }
  assert.equal(gate.protections(),0);
  assert.equal((await gate.run('/dashboard/home')).status,307);
  assert.equal((await gate.run('/waitlist/not-a-public-page')).status,307);
});
