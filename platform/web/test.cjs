// Feed controlled FastBlood requests to the built adapter in a real browser.
// Only the WASM bridge is replaced. No server, external requests or saved user state.
const assert=require('node:assert/strict')
const fs=require('node:fs/promises')
const path=require('node:path')
const {chromium,webkit}=require('playwright-core')
const host=path.resolve(__dirname,'../../build/web/window.js')
const fixture=`
<!doctype html><html data-app="smoke"><body>
<button id="go">Choose</button>
<script type="module">
import {openWindow} from './window.js'
window.events=[];window.copies=[];window.queue=[]
Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>copies.push(t)}})
const app=await openWindow()
document.querySelector('#go').onclick=()=>app.step()
window.ready=true
</script></body></html>`
const bridge=`
export async function openWindow() {
  const codec=new TextEncoder()
  return {
    step:()=>({wakeup:{kind:'never'}}),close(){},ask:()=>false,
    take:name=>codec.encode(name==='page_ask'?(queue.shift()||''):''),
    give:(name,bytes,ok)=>{
      if(name!=='page_answer')return
      const value=new TextDecoder().decode(bytes)
      const cut=value.indexOf('\\n')
      window.events.push({name:value.slice(0,cut),data:value.slice(cut+1),ok})
    }
  }
}`
// A page with a canvas and one field, as Blood's host lays them out. Events are only written down.
const controls=`
<!doctype html><html><body style="margin:0">
<div id="surface" tabindex="0" style="position:relative;width:800px;height:600px"><div id="access">
<button aria-label="文字" style="position:absolute;left:0;top:0;width:60px;height:30px"></button>
<button id="canvas" style="position:absolute;left:100px;top:0;width:700px;height:600px"></button>
<input id="field" style="position:absolute;left:200px;top:200px;width:200px;height:40px" value="夜跑">
</div><div id="access-overlay"></div></div>
<input id="outside">
<script type="module">
import {openWindow} from './window.js'
window.sent=[];window.queue=[]
window.app=await openWindow()
app.send=(...event)=>sent.push(event)
window.steps=()=>app.step(0)
steps()
window.ready=true
</script></body></html>`
const canvasBridge=`
export async function openWindow(){
  let first=true
  return {close(){},ask:()=>false,take:name=>new TextEncoder().encode(name==='page_ask'?(queue.shift()||''):''),give(){},step:(...event)=>{
    window.stepped=event
    // The field's words are drawn by the canvas once, and then the field takes their place.
    const runs=first?[{text:'夜跑',x:200,y:202,w:100,h:36,size:32,weight:700,ink:'rgba(255, 255, 255, 0.02)',align:0,overlay:false}]:[]
    first=false
    return {wakeup:{kind:'never'},focus:2n,modal:false,runs,controls:[
      {id:1n,name:'文字',role:7,flags:0,overlay:false,value:'',rect:[0,0,60,30]},
      {id:4n,name:'发送',role:7,flags:8,overlay:false,value:'',rect:[62,0,30,30]},
      {id:2n,name:'',role:0,flags:0,overlay:false,value:'',rect:[100,0,700,600]},
      {id:3n,name:'编辑文字',role:8,flags:0,overlay:false,value:'夜跑',rect:[200,200,200,40]}]}
  }}
}`
async function input(browser){
  const page=await browser.newPage()
  const issues=[];page.on('pageerror',err=>issues.push(String(err)))
  await page.route(/^https?:/,route=>{
    const p=new URL(route.request().url()).pathname
    if(p==='/')return route.fulfill({contentType:'text/html',body:controls})
    if(p==='/window.js')return route.fulfill({path:host,contentType:'application/javascript'})
    return route.fulfill({body:p==='/blood_window.js'?canvasBridge:'',contentType:'application/javascript'})
  })
  await page.goto('http://localhost/')
  await page.waitForFunction(()=>window.ready)
  // Fires one key and answers what the app got and whether the browser was kept from it.
  const key=(on,name,more={},type='keydown')=>page.evaluate(([on,name,more,type])=>{
    sent.length=0
    const mac=/Mac/.test(navigator.platform)
    if(more.cmd)more[mac?'metaKey':'ctrlKey']=true
    const e=new KeyboardEvent(type,{key:name,bubbles:true,cancelable:true,...more})
    ;(on?document.getElementById(on):document.body).dispatchEvent(e)
    return {sent:sent.map(e=>[...e]),taken:e.defaultPrevented}
  },[on,name,more,type])
  const got=async(on,name,more,event,type)=>assert.deepEqual(await key(on,name,more,type),{sent:[event],taken:true},JSON.stringify([on,name,more]))
  const left=async(on,name,more,type)=>assert.deepEqual(await key(on,name,more,type),{sent:[],taken:false},JSON.stringify([on,name,more]))
  for(const on of [null,'canvas']){
    await got(on,'z',{cmd:true},[7,1,122])
    await got(on,'Z',{cmd:true,shiftKey:true},[7,3,122])
    await got(on,'k',{cmd:true},[7,1,107])
    await got(on,'t',{},[8,0,0,116])
    await got(on,'v',{},[8,0,0,118])
    await got(on,'ArrowUp',{},[7,0,0xF700])
    await got(on,'ArrowRight',{shiftKey:true,repeat:true},[7,18,0xF703])
    await got(on,'Delete',{},[7,0,0xF728])
    await got(on,'Backspace',{},[7,0,127])
    await got(on,'Escape',{},[7,0,27])
    await got(on,' ',{},[7,0,32])
    await got(on,' ',{},[18,0,32],'keyup')
    // The browser keeps its own shortcuts, and Tab still walks through the buttons.
    for(const name of ['r','w','t','n','l','f','p','d','g','0','=','-','ArrowLeft'])await left(on,name,{cmd:true})
    await left(on,'Tab',{})
  }
  // A field keeps typing, its own undo and input methods.
  for(const name of ['t','v',' ','Delete','Backspace','ArrowLeft','Enter','Escape'])await left('field',name)
  for(const name of ['z','a','c','x','v'])await left('field',name,{cmd:true})
  await left('field','a',{isComposing:true});await left('field','ArrowDown',{isComposing:true})
  await left(null,'t',{isComposing:true})
  await got('field','ArrowDown',{},[7,0,0xF701]);await got('field','k',{cmd:true},[7,1,107])
  await left('outside','t');await left('outside','z',{cmd:true})

  const wheel=more=>page.evaluate(more=>{
    sent.length=0
    const e=new WheelEvent('wheel',{clientX:300,clientY:150,bubbles:true,cancelable:true,...more})
    document.getElementById('canvas').dispatchEvent(e)
    return {sent:sent.map(e=>[...e]),taken:e.defaultPrevented}
  },more)
  const precise=1<<22
  assert.deepEqual(await wheel({deltaX:3,deltaY:9}),{sent:[[3,0,4800,2400],[6,precise,-48,-144]],taken:true})
  assert.deepEqual(await wheel({deltaY:-20,metaKey:true}),{sent:[[3,0,4800,2400],[6,precise|1,0,320]],taken:true})
  assert.deepEqual(await wheel({deltaY:-10,ctrlKey:true}),{sent:[[3,0,4800,2400],[6,precise|1,0,384]],taken:true})
  assert.deepEqual((await wheel({deltaY:1,deltaMode:1})).sent[1],[6,precise,0,-384])

  await page.mouse.click(300,150,{button:'right'})
  const press=await page.evaluate(()=>sent.filter(e=>e[0]===4||e[0]===5))
  assert.deepEqual(press,[[4,1<<16,4800,2400],[5,1<<16,4800,2400]])
  await page.keyboard.down('Shift');await page.mouse.move(310,150);await page.evaluate(()=>app.step(0,4,0,1,1))
  assert.equal(await page.evaluate(()=>stepped[2]),2,'a click does not say that Shift is held')
  await page.keyboard.up('Shift')

  const pointer=async(x,y)=>{await page.mouse.move(x,y);return page.evaluate(()=>document.getElementById('surface').style.cursor)}
  assert.equal(await pointer(20,15),'pointer','no hand over a button')
  assert.equal(await pointer(80,15),'','a button that is off still shows a hand')
  assert.equal(await pointer(300,150),'','a hand over the canvas')
  assert.equal(await pointer(300,220),'text','no text pointer over a field')
  const tell=async shape=>{await page.evaluate(q=>{queue.push(q);steps()},'asset\nbc-pointer/'+shape);await page.waitForTimeout(20)}
  await tell('nwse')
  assert.equal(await pointer(300,150),'nwse-resize','no pointer of a handle over the canvas')
  assert.equal(await pointer(20,15),'pointer','the pointer of the canvas stays over a button')
  await tell('');assert.equal(await pointer(300,150),'','the pointer of a handle stays')

  await page.evaluate(()=>steps());await page.waitForTimeout(20)
  const look=await page.evaluate(()=>{const c=getComputedStyle(document.querySelector('#field'));return [c.fontSize,c.fontWeight,c.color,c.textAlign]})
  assert.deepEqual(look,['32px','700','rgb(255, 255, 255)','left'],'a field does not keep the look of its words')
  assert.deepEqual(issues,[])
  await page.close()
  console.log('Canvas input OK: keys, fields, input methods, browser shortcuts, scroll, pinch, right button, held keys, pointer shapes, field styles')
}
async function smoke(){
  const browser=await (process.env.WEBKIT?webkit:chromium).launch({executablePath:process.env.WEBKIT||process.env.CHROMIUM})
  try{
    const page=await browser.newPage()
    const issues=[]
    page.setDefaultTimeout(5000)
    page.on('pageerror',err=>issues.push(String(err)))
    await page.route(/^https?:/,route=>{
      const p=new URL(route.request().url()).pathname
      if(p==='/')return route.fulfill({contentType:'text/html',body:fixture})
      if(p==='/window.js')return route.fulfill({path:host,contentType:'application/javascript'})
      if(p==='/blood_window.js')return route.fulfill({body:bridge,contentType:'application/javascript'})
      if(p==='/assets/old.txt')return route.fulfill({body:'kept'})
      issues.push(p);return route.abort()
    })
    await page.goto('http://localhost/')
    await page.waitForFunction(()=>window.ready)
    async function send(ask) {
      await page.evaluate(q=>queue.push(q),ask)
      await page.click('#go')
    }
    const answer=async()=>{
      await page.waitForFunction(()=>window.events.length)
      return page.evaluate(()=>events.shift())
    }
    async function pick(kind,file){
      const [picker]=await Promise.all([page.waitForEvent('filechooser'),send('asset\nbc-import/'+kind)])
      if(file)await picker.setFiles(file)
      else await picker.element().dispatchEvent('cancel')
      const msg=await answer()
      assert.equal(msg.name,'bc-import/'+kind)
      return msg
    }
    const png=await page.evaluate(()=>{
      const c=document.createElement('canvas');c.width=48;c.height=32
      const g=c.getContext('2d');g.fillStyle='#ff0000';g.fillRect(0,0,48,32)
      return c.toDataURL('image/png').split(',')[1]
    })
    const image=await pick('image',{name:'sample.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')})
    assert.equal(image.ok,1)
    const data=JSON.parse(image.data)
    assert.equal(data.w,48);assert.equal(data.h,32);assert.equal(data.preview.length,1089)
    assert(data.preview.every(n=>n===0xff0000ff))
    assert(data.image.startsWith('data:image/png;base64,iVBORw0KGgo'))
    for(const kind of ['board','project','reviews']){
      const source='{"text":"中文 🎨"}'
      const result=await pick(kind,{name:'test.json',mimeType:'application/json',buffer:Buffer.from(source)})
      assert.equal(result.ok,1);assert.equal(result.data,source)
    }
    assert.equal((await pick('image',{name:'bad.png',mimeType:'image/png',buffer:Buffer.from('<html>bad</html>')})).ok,0)
    assert.equal((await pick('project')).ok,0)
    assert.equal((await pick('reviews',{name:'huge.json',mimeType:'application/json',buffer:Buffer.alloc(1048577)})).ok,0)
    await send('asset\nold.txt')
    assert.deepEqual(await answer(),{name:'old.txt',data:'kept',ok:1})
    await send('clip\nplain')
    const html='<!doctype html><html><body>设计<script>window.ran=true</script></body></html>'
    const [download]=await Promise.all([page.waitForEvent('download'),send('clip\n'+html)])
    assert.equal(await fs.readFile(await download.path(),'utf8'),html)
    assert.equal(download.suggestedFilename(),'blood-canvas.html')
    const named='<!doctype html>\n<html lang="zh-CN" data-file="登录-注册.html"><head></head></html>'
    const [second]=await Promise.all([page.waitForEvent('download'),send('clip\n'+named)])
    assert.equal(second.suggestedFilename(),'登录-注册.html')
    assert.deepEqual(await page.evaluate(()=>copies),['plain',html,named])
    assert.equal(await page.evaluate(()=>window.ran),undefined)
    assert.deepEqual(issues,[])
    console.log('Web adapter OK: image, board, project, reviews, cancel, invalid/oversized files, assets, clipboard, HTML download')
    await input(browser)
  }finally{await browser.close()}
}
smoke().catch(err=>{console.error(err);process.exitCode=1})
