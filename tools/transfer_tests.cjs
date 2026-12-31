// Run with Playwright, see transfer.md. All pages are local and run offline.
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {createHash}=require('node:crypto');
const {chromium,webkit}=require('playwright-core');

async function download(page,selector){
  const [file]=await Promise.all([page.waitForEvent('download'),page.click(selector)]);
  return fs.readFile(await file.path(),'utf8');
}
async function demo(page,key,width,height) {
  const base=path.join(__dirname,'..','examples',key);
  const project=JSON.parse(await fs.readFile(base+'.json','utf8'));
  const frames=new Map(project.frames.map(f=>[f.id,f.board]));
  assert.equal(frames.size,3);
  assert.equal(project.project,key);
  const file=base+'.html';
  const source=await fs.readFile(file,'utf8');
  const js=source.split('<script>')[1].split('</script>')[0];
  assert(source.includes("script-src 'sha256-"+createHash('sha256').update(js).digest('base64')+"'"));
  await page.setViewportSize({width,height});
  await page.goto(pathToFileURL(file).href);
  const screen=async id=>assert.equal(await page.textContent('#name'),frames.get(id).name);
  const click=action=>page.click('section:visible [data-action="'+action+'"]');
  await screen(1);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  if(key==='night-run'){
    await page.setViewportSize({width:375,height:590});
    await page.locator('#view').evaluate(el=>el.scrollTop=el.scrollHeight);
  }
  await click('navigate');await screen(2);
  await click('back');await screen(1);
  if(key==='night-run'){
    assert(await page.locator('#view').evaluate(el=>el.scrollTop>0));
    await page.setViewportSize({width,height});
  }
  await click('navigate');await screen(2);
  await click('navigate');await screen(3);await click('reset');await screen(1);
  await page.click('#review');await click('navigate');
  await page.fill('#message','字'.repeat(86));
  assert(await page.isDisabled('#save'));
  const text='按钮需要更醒目 <script>bad()</script> "引用"';
  await page.fill('#message',text);await page.click('#save');await page.click('#export');
  const payload=JSON.parse(await download(page,'#download'));
  assert.equal(payload.project,key);assert.equal(payload.revision,project.revision);
  const [note]=payload.comments;
  const control=frames.get(1).layers.find(l=>l.action==='navigate');
  assert.equal(note.node,control.id);assert.equal(note.text,text);assert.equal(note.frame,1);
  assert(note.x>=control.x&&note.x<control.x+control.w&&note.y>=control.y&&note.y<control.y+control.h);
  await page.click('#copy');
  await page.waitForFunction(()=>!document.querySelector('#json').hidden||document.querySelector('#result').textContent.includes('已复制'));
  if(await page.isVisible('#json'))assert.deepEqual(JSON.parse(await page.inputValue('#json')),payload);
  await page.click('#close');await page.click('.pin');await page.click('#remove');
  assert.equal(await page.locator('.pin').count(),0);
  console.log(key,width+'×'+height,'navigation, back, reset and review JSON OK');
}
// The player itself: where a page stands, how it answers clicks and keys.
async function player(page){
  await page.goto(pathToFileURL(path.join(__dirname,'..','examples','night-run.html')).href);
  const box=sel=>page.locator(sel).boundingBox();
  const name=()=>page.textContent('#name');
  await page.setViewportSize({width:1440,height:900});
  await page.waitForFunction(()=>document.querySelector('#device').className==='phone');
  let d=await box('#device'),bar=await box('.toolbar');
  assert(Math.abs(d.x+d.width/2-720)<1&&d.y>=bar.height+10&&d.y+d.height<=890&&bar.height<=46);
  assert(!await page.isVisible('#export')&&!await page.locator('#agent-guide').evaluate(e=>e.getBoundingClientRect().width>1));
  await page.locator('section:visible').click({position:{x:8,y:8}});
  assert.equal(await page.locator('.lit').count(),1);
  await page.waitForFunction(()=>!document.querySelector('.lit'));
  const seen=[await name()];
  for(const key of ['ArrowRight','ArrowRight','ArrowRight','ArrowLeft']){await page.keyboard.press(key);seen.push(await name())}
  assert(seen[0]!==seen[1]&&seen[1]!==seen[2]&&seen[2]===seen[3]&&seen[4]===seen[1]);
  await page.click('#reset');assert.equal(await name(),seen[0]);
  // A page higher than the phone scrolls inside its frame.
  await page.locator('section:visible').evaluate(e=>{e.style.height='1600px'});
  await page.setViewportSize({width:1440,height:901});
  await page.waitForFunction(()=>{const v=document.querySelector('#view');return v.scrollHeight>v.clientHeight+100});
  d=await box('#device');assert(d.y+d.height<=901);
  await page.reload();
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.evaluate(()=>document.getAnimations().length),0);
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.keyboard.press('ArrowLeft');
  assert.equal(await page.evaluate(()=>document.getAnimations().length),1);
  // On a phone there is no frame: the page has the whole width.
  await page.setViewportSize({width:430,height:844});
  await page.waitForFunction(()=>!document.querySelector('#device').className);
  const s=await box('#sheet');assert(s.x===0&&Math.abs(s.width-430)<1);
  console.log('player frame, keys, highlight and motion OK');
}
async function transfer(page){
  await page.goto(pathToFileURL(path.join(__dirname,'transfer.html')).href);
  const hostile='<!doctype html><html><body><script>window.injected=true</script></body></html>';
  await page.fill('#html',hostile);
  assert.equal(await download(page,'#save-html'),hostile);
  assert.equal(await page.evaluate(()=>window.injected),undefined);
  assert.equal(await page.locator('iframe,object,embed').count(),0);
  await page.fill('#project','{');
  assert(await page.isDisabled('#save-project'));
  const project='{"schema":1,"project":"safe","frames":[{"id":1}],"revision":1}';
  page.once("dialog", dialog=>dialog.accept());
  await page.setInputFiles('#project-file',{name:'sample.json',mimeType:'application/json',buffer:Buffer.from(project)});
  await page.waitForFunction(()=>document.querySelector('#project').value.length>0&&document.querySelector('#save-project').disabled===false);
  assert.equal(await download(page,'#save-project'),project);
  for(const format of ['png','jpeg','webp']){
    const uri=await page.evaluate(mime=>{
      const c=document.createElement('canvas');c.width=60;c.height=15;
      const ctx=c.getContext('2d');ctx.fillStyle='#ff0000';ctx.fillRect(0,0,60,15);
      return c.toDataURL(mime);
    },'image/'+format);
    await page.setInputFiles('#image-file',{name:'sample.'+format,mimeType:'image/'+format,buffer:Buffer.from(uri.split(',')[1],'base64')});
    await page.waitForFunction(()=>!document.querySelector('#copy-image').disabled);
    const obj=JSON.parse(await page.inputValue('#image-json'));
    assert.equal(obj.w,60);assert.equal(obj.h,15);
    assert.equal(obj.preview.length,1089);
    assert(obj.preview.every(v=>Number.isInteger(v)&&v>=0&&v<=4294967295));
    if(format==='png') assert(obj.preview.every(v=>v===0xff0000ff));
    assert(obj.image.startsWith('data:image/png;base64,iVBORw0KGgo'));
  }
  const large=await page.evaluate(()=>{
    const canvas=document.createElement('canvas');canvas.width=canvas.height=1700;
    const ctx=canvas.getContext('2d'),image=ctx.createImageData(1700,1700);
    let r=12345;
    for(let i=0;i<image.data.length;i+=4){
      r=(Math.imul(r,1664525)+1013904223)>>>0;
      image.data.set([r>>>24,(r>>>16)&255,(r>>>8)&255,255],i);
    }
    ctx.putImageData(image,0,0);
    return canvas.toDataURL('image/png');
  });
  await page.setInputFiles('#image-file',{name:'noise.png',mimeType:'image/png',buffer:Buffer.from(large.split(',')[1],'base64')});
  await page.waitForFunction(()=>document.querySelector('#image-status').textContent.includes('超过 8 MiB'));
  assert(await page.isDisabled('#copy-image'));
  await page.selectOption('#size','512');
  await page.waitForFunction(()=>!document.querySelector('#copy-image').disabled);
  const reduced=JSON.parse(await page.inputValue('#image-json'));
  assert.equal(reduced.w,512);assert.equal(reduced.h,512);
  await page.setInputFiles('#image-file',{name:'bad.png',mimeType:'image/png',buffer:Buffer.from(hostile)});
  await page.waitForFunction(()=>document.querySelector('#copy-image').disabled);
  assert.equal(await page.inputValue('#image-json'),'');
}
(async()=>{
  const browser=await (process.env.WEBKIT?webkit:chromium).launch({executablePath:process.env.WEBKIT||process.env.CHROMIUM});
  try {
    const page=await browser.newPage({viewport:{width:375,height:590},offline:!process.env.WEBKIT});
    // WebKit's offline flag also blocks file: URLs, so reject HTTP requests explicitly.
    await page.route(/^https?:/,route=>route.abort());
    page.setDefaultTimeout(12000);
    const issues=[];
    page.on('pageerror',err=>issues.push(String(err)));
    page.on('console',e=>{if(e.type()==='error')issues.push(e.text())});
    page.on('request',req=>{if(/^https?:/.test(req.url()))issues.push(req.url())});
    await transfer(page);
    await player(page);
    await demo(page,'night-run',390,844);
    await demo(page,'orders',1440,900);
    assert.deepEqual(issues,[]);
    console.log('offline transfer OK');
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
