// End-to-end test for the real, compiled Blood app. Use a fresh browser profile
// and serve a disposable copy of the build over a loopback-only random port.
// walk.cjs reuses `open_app`, so what a control is called is written once, here.
const assert=require('node:assert/strict')
const http=require('node:http')
const fs=require('node:fs/promises')
const os=require('node:os')
const path=require('node:path')
const {chromium}=require('playwright-core')
const root=path.resolve(__dirname,'../..')
const KEY='fast:com.fastagi.bloodcanvas'

// The accessible name of every control the tests press. A list is a path: menus first.
const UI={
  sample:'打开示例',blank:'空白画布',
  menu:'主菜单',files:['主菜单','打开、导入与批注'],model:['主菜单','用本机模型生成'],
  pictures:['添加','图片与更多'],picture:'选择图片文件',
  html:'导出独立 HTML',project:'打开项目',board:'导入画板',comments:'导入批注文件',accept:'应用设计',
  web:'规划 Web',page:'＋ 页面',offline:'离线创建',
  layers:'图层',add:'添加',zoom:'缩放',export:'导出',play:'播放',more:'更多',color:'颜色',
  undo:['主菜单','撤销'],redo:['主菜单','重做'],hand:['选择选项','平移'],select:['选择选项','选择'],
  fold:'收起左栏',close:'关闭',back:'返回',reset:'回起点',leave:'画布',send:'发送',
}

// A copy of the build behind a random port, one browser, and a fresh profile per page.
async function open_app(launch={}){
  const temp=await fs.mkdtemp(path.join(os.tmpdir(),'bc-web-'))
  const server=http.createServer(async(req,res)=>{
    const file=req.url==='/'?'index.html':req.url.slice(1)
    if(file==='favicon.ico'){res.writeHead(204);res.end();return}
    if(!/^[a-zA-Z0-9._-]+$/.test(file)){res.writeHead(404);res.end();return}
    try{
      const data=await fs.readFile(path.join(temp,file))
      const types={'.html':'text/html; charset=utf-8','.js':'application/javascript','.wasm':'application/wasm'}
      res.setHeader('content-type',types[path.extname(file)]||'text/plain')
      res.end(data)
    }catch{res.writeHead(404);res.end()}
  })
  let browser
  const close=async()=>{
    await browser?.close()
    server.close()
    await fs.rm(temp,{recursive:true,force:true})
  }
  try{
    await fs.cp(path.join(root,'build/web'),temp,{recursive:true})
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
    browser=await chromium.launch({executablePath:process.env.CHROMIUM,...launch})
  }catch(err){await close();throw err}
  const page_of=async options=>{
    const ctx=await browser.newContext({viewport:{width:1440,height:900},permissions:[],...options})
    const page=await ctx.newPage()
    page.setDefaultTimeout(7500)
    const errors=[]
    page.on('pageerror',err=>errors.push(String(err)))
    page.on('console',msg=>{if(msg.type()==='error')errors.push(msg.text())})
    await page.goto('http://127.0.0.1:'+server.address().port)
    await page.waitForFunction(()=>document.querySelector('#access button')||!document.querySelector('#error').hidden)
    assert.equal(await page.textContent('#error'),'')
    // Menus come last and lie on top, so the last control of a name is the one a person sees.
    const ui=name=>page.getByRole('button',{name,exact:true}).last()
    const hit=async names=>{
      for(const name of [names].flat()){
        const control=ui(name)
        await control.waitFor({state:'visible'})
        const r=await control.boundingBox()
        await page.mouse.click(r.x+r.width/2,r.y+r.height/2)
      }
    }
    const pick=async(name,file)=>{
      const [chooser]=await Promise.all([page.waitForEvent('filechooser'),hit(name)])
      await chooser.setFiles(file)
    }
    const saved=()=>page.evaluate(key=>JSON.parse(localStorage.getItem(key)||'null'),KEY)
    // Waits until what the app has kept passes `test`, and answers it.
    const kept=async(test,what='saved state')=>{
      for(const end=Date.now()+7500;Date.now()<end;){
        const now=await saved()
        if(now&&test(now))return now
        await page.waitForTimeout(40)
      }
      throw Error('Never happened: '+what)
    }
    return {ctx,page,errors,ui,hit,pick,saved,kept}
  }
  return {temp,page_of,close}
}

// The canvas is the largest control without a name.
async function middle(page){
  return page.evaluate(()=>{
    const all=[...document.querySelectorAll('#access button')].filter(b=>!b.ariaLabel).map(b=>b.getBoundingClientRect())
    const r=all.sort((a,b)=>b.width*b.height-a.width*a.height)[0]
    return {x:r.x+r.width/2,y:r.y+r.height/2,w:r.width,h:r.height}
  })
}

// Sample the composited screen, including Canvas2D fallback or WebGPU, editor labels
// and overlays. Reading only persisted JSON would miss an invisible triangle mesh.
// The view is centred on the picture, so it is in the middle of the canvas.
async function imagePixels(page,samples=[]){
  const {x,y}=await middle(page)
  const png=await page.screenshot({clip:{x:Math.floor(x)-48,y:Math.floor(y)-48,width:96,height:96}})
  return page.evaluate(async ([data,samples])=>{
    const image=new Image()
    image.src='data:image/png;base64,'+data
    await image.decode()
    const canvas=document.createElement('canvas')
    canvas.width=canvas.height=96
    const ctx=canvas.getContext('2d')
    ctx.drawImage(image,0,0)
    if(samples.length)return samples.map(([x,y])=>Array.from(ctx.getImageData(x,y,1,1).data))
    const rgba=ctx.getImageData(0,0,96,96).data
    let count=0
    for(let i=0;i<rgba.length;i+=4)if(rgba[i]>220&&rgba[i+1]<65&&rgba[i+2]<65)count++
    return count
  },[png.toString('base64'),samples])
}

// Seed the temporary test profile with controlled geometry. The authoring
// interactions have already been verified above against the imported image.
async function checkGeometry(page,doc,image){
  Object.assign(doc,{bx:0,by:0,cx:240,cy:300,zoom:100,others:[],pick:256})
  Object.assign(doc.doc,{paper:8,w:480,h:600})
  const render=async layer=>{
    doc.doc.layers=[layer]
    // Before the app starts, but after the closing page has saved its own state.
    await page.addInitScript(([key,d])=>localStorage.setItem(key,d),[KEY,JSON.stringify(doc)])
    await page.reload()
    await page.waitForFunction(()=>document.querySelector('#access button'))
    return imagePixels(page,[[48,48],[20,48],[80,48],[48,20],[10,10],[14,32]])
  }
  const oval=await render({kind:'ellipse',x:200,y:280,w:80,h:40,ink:4,id:1})
  assert(oval[0][0]>220&&oval[0][1]<155&&oval[0][2]<119)
  assert(oval[1][1]<155&&oval[2][1]<155)
  assert(oval[3][2]>230&&oval[4][2]>230&&oval[5][2]>230)
  const layer={...image,x:200,y:260,w:80,h:80,id:1}
  layer.preview=image.preview.map((_,i)=>i%33<16?0xff0000ff:0x0000ffff)
  const split=await render(layer)
  assert(split[1][0]>220&&split[1][2]<50)
  assert(split[2][2]>220&&split[2][0]<50)
  layer.preview=image.preview.map(()=>0xff000080)
  const alpha=await render(layer)
  // Half red on white is 127 where colours mix as in a web page, 187 where the GPU mixes them as light.
  assert(alpha[1][0]>220&&alpha[1][2]>110&&alpha[1][2]<200)
  if(alpha[1][2]>160)console.log(`NOTE half-transparent colours look lighter here (${alpha[1][2]}) than in the exported page (127)`)
  console.log('Canvas pixels OK: ellipse, two-color preview, translucent preview')
}

async function test(){
  const app=await open_app()
  let page
  try{
    const run=await app.page_of({viewport:{width:1440,height:960}})
    const {ctx,errors,hit,pick,saved,kept}=run
    page=run.page
    await hit(UI.sample)
    const first=await kept(s=>s.doc.layers.length>10&&s.others.length===2,'the sample opens')
    const words=[first.doc,...first.others.map(f=>f.board)].flatMap(d=>d.layers.map(l=>l.text))
    assert(words.includes('确认报名')&&words.includes('报名成功')&&words.includes('立即报名'))
    assert(await page.locator('#back').evaluate(c=>c.width>500&&c.height>500))
    console.log('Start screen → sample OK')
    await hit(UI.pictures)
    const png=await page.evaluate(()=>{
      const c=document.createElement('canvas');c.width=48;c.height=32
      const g=c.getContext('2d');g.fillStyle='#ff0000';g.fillRect(0,0,48,32)
      return c.toDataURL('image/png').split(',')[1]
    })
    await pick(UI.picture,{name:'sample.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')})
    const image=(await kept(s=>s.doc.layers.at(-1)?.kind==='image','the picture is kept')).doc.layers.at(-1)
    assert(image.image.startsWith('data:image/png;base64,'));assert.equal(image.w,48);assert.equal(image.h,32)
    assert.equal(image.preview.length,1089);assert(image.preview.every(n=>n===0xff0000ff))
    if(process.env.SHOT)await page.screenshot({path:process.env.SHOT+"-image.png"})
    console.log('Image picker → WASM → persisted layer and RGBA OK')
    await hit(UI.files)
    const [download]=await Promise.all([page.waitForEvent('download'),hit(UI.html)])
    const file=await fs.readFile(await download.path(),'utf8')
    assert(file.startsWith('<!doctype html>')&&file.includes(image.image))
    assert.equal(download.suggestedFilename(),'城市夜跑报名.html')
    console.log('Downloaded HTML with imported PNG',file.length)
    await download.saveAs(path.join(app.temp,'proof.html'))
    const preview=await ctx.newPage()
    preview.setDefaultTimeout(5000)
    await preview.goto(require('node:url').pathToFileURL(path.join(app.temp,'proof.html')).href)
    assert.equal(await preview.textContent('#name'),'活动详情')
    await preview.click('section:visible [data-action=navigate]')
    assert.equal(await preview.textContent('#name'),'确认报名')
    await preview.click('#review')
    await preview.click('section:visible [data-action=navigate]')
    await preview.fill('#message','按钮文案再明确一些')
    await preview.click('#save')
    await preview.click('#export')
    const [json]=await Promise.all([preview.waitForEvent('download'),preview.click('#download')])
    const comments=await fs.readFile(await json.path())
    await preview.close()
    await pick(UI.comments,{name:'feedback.json',mimeType:'application/json',buffer:comments})
    const review=await kept(s=>s.comments.some(c=>c.text==='按钮文案再明确一些'),'the comment comes back')
    assert.equal(review.comments[0].frame,2)
    console.log('Offline HTML → review JSON → WASM comment OK')
    await pick(UI.project,path.join(root,'examples/orders.json'))
    assert.equal((await kept(s=>s.project==='orders','the project opens')).doc.name,'订单列表')
    console.log('Editable project import OK')
    if(!await run.ui(UI.board).count())await hit(UI.files)
    await pick(UI.board,path.join(root,'examples/tide.json'))
    await hit(UI.accept)
    await kept(s=>s.doc.layers.some(l=>l.text==='TIDE'),'the board is taken')
    console.log('Board JSON → preview → accept OK')
    if(process.env.SHOT)await page.screenshot({path:process.env.SHOT})
    // Exercise the real offline planning workflow with no model or network dependency.
    await hit(UI.model)
    await hit(UI.web)
    await hit(UI.page)
    await hit(UI.offline)
    const expanded=await kept(s=>s.others.length===6,'four planned screens')
    assert.equal(expanded.doc.w,1440)
    assert.equal(expanded.active,expanded.start_id)
    await hit(UI.undo)
    await kept(s=>s.others.length===2,'one undo takes the planned screens back')
    console.log('Offline planning → four Web screens → single undo OK')
    await checkGeometry(page,await saved(),image)
    assert.deepEqual(errors,[])
  }catch(err){
    if(page&&!page.isClosed()){
      const detail=await page.evaluate(()=>document.querySelector('#error')?.textContent).catch(()=>'')
      if(detail)console.error(detail)
      if(process.env.SHOT)await page.screenshot({path:process.env.SHOT})
    }
    throw err
  }finally{await app.close()}
}
module.exports={open_app,middle,UI,KEY}
if(require.main===module)test().catch(err=>{console.error(err);process.exitCode=1})
