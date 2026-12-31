// Walks through the built app the way a person does and leaves a picture of every step.
// It goes on after a problem, lists them all at the end, and fails when there is one.
//   OUT=/some/folder node platform/web/walk.cjs      needs a build, NODE_PATH and CHROMIUM like smoke.cjs
const assert=require('node:assert/strict')
const fs=require('node:fs/promises')
const os=require('node:os')
const path=require('node:path')
const {pathToFileURL}=require('node:url')
const {open_app,middle,UI,KEY}=require('./smoke.cjs')

const VIEWS=[
  {name:'1440-light',alone:true,viewport:{width:1440,height:900},colorScheme:'light'},
  {name:'1440-dark',viewport:{width:1440,height:900},colorScheme:'dark'},
  {name:'1040-light',viewport:{width:1040,height:720},colorScheme:'light'},
  {name:'1040-dark',viewport:{width:1040,height:720},colorScheme:'dark'},
]
const TITLE='沿江夜跑', TYPED='城市夜跑', SLOW_MS=25

const boards=s=>[{id:s.active,x:s.bx,y:s.by,board:s.doc},...s.others]
// Nothing ever lies over these words, so a click is sure to choose them.
const FREE='滨江公园北门集合'
const layer=(s,text)=>{
  for(const f of boards(s)){const l=f.board.layers.find(l=>l.text===text&&!l.hidden);if(l)return {f,l}}
}
const p95=list=>[...list].sort((a,b)=>a-b)[Math.min(list.length-1,Math.floor(list.length*0.95))]

// The time between the frames the browser shows while `work` runs.
async function frame_times(page,work){
  await page.evaluate(()=>{
    window.frame_times=[];window.frame_on=true
    let last=performance.now()
    const next=now=>{window.frame_times.push(now-last);last=now;if(window.frame_on)requestAnimationFrame(next)}
    requestAnimationFrame(next)
  })
  await work()
  return page.evaluate(()=>{window.frame_on=false;return window.frame_times.slice(2)})
}
const tell=(name,times)=>{
  const mean=times.reduce((a,b)=>a+b,0)/times.length
  console.log(`${name}: p95 ${p95(times).toFixed(1)} ms, mean ${mean.toFixed(1)} ms, worst ${Math.max(...times).toFixed(1)} ms, ${times.length} frames`)
  return p95(times)
}

// Every named control on the page and every text field, as the browser lays them out.
const controls=page=>page.evaluate(()=>[...document.querySelectorAll('#access button,#access input,#access-overlay button,#access-overlay input')].map(b=>{
  const r=b.getBoundingClientRect(), c=getComputedStyle(b)
  return {field:b.tagName==='INPUT',name:b.ariaLabel||'',text:b.value||b.placeholder||'',x:r.x,y:r.y,w:r.width,h:r.height,
    size:parseFloat(c.fontSize),room:b.clientWidth,need:b.scrollWidth,holds:!!b.querySelector('button,input')}
}).filter(c=>c.name&&c.w>0&&c.h>0))

async function walk(app,view,out){
  const run=await app.page_of({viewport:view.viewport,colorScheme:view.colorScheme})
  const {ctx,page,errors,hit,kept,saved}=run
  const found=[], seen=new Set()
  let n=0
  const report=(step,what)=>{if(!seen.has(what)){seen.add(what);found.push({view:view.name,line:`${step}: ${what}`})}}
  const picture=async(name,from=page)=>{
    await from.waitForTimeout(180)
    await from.screenshot({path:path.join(out,`${view.name}-${String(++n).padStart(2,'0')}-${name}.png`)})
  }
  // What a machine can see: controls outside the window, controls across each other, words cut off.
  const lint=async name=>{
    const all=await controls(page), {width,height}=view.viewport
    for(const c of all){
      if(c.x<-1||c.y<-1||c.x+c.w>width+1||c.y+c.h>height+1)report(name,`“${c.name}” is partly outside the window`)
      if(c.field&&c.text&&c.need>c.room+1)report(name,`the field “${c.name}” cuts off its words`)
    }
    const small=all.filter(c=>!c.holds)
    for(let i=0;i<small.length;i++)for(let j=i+1;j<small.length;j++){
      const a=small[i],b=small[j]
      const w=Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x), h=Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)
      if(w<3||h<3)continue
      const inside=w*h>=0.98*Math.min(a.w*a.h,b.w*b.h)
      if(!inside)report(name,`“${a.name}” and “${b.name}” overlap`)
    }
  }
  const step=async(name,work)=>{
    try{await work();await picture(name);await lint(name)}
    catch(err){report(name,String(err.message||err).split('\n')[0]);await picture(name+'-FAILED').catch(()=>{})}
  }
  // Where a layer is on the screen, from what the app has kept.
  const spot=async text=>{
    await page.waitForTimeout(650)
    const s=await saved(), hit=layer(s,text), m=await middle(page), z=s.zoom/100
    if(!hit)throw Error(`No layer says ${text}`)
    const {f,l}=hit
    return {x:m.x+(f.x+l.x+Math.min(l.w,l.h*2)/2-s.cx)*z,y:m.y+(f.y+l.y+l.h/2-s.cy)*z,z,l}
  }
  const free=async()=>{const m=await middle(page);return {x:m.x-m.w/2+30,y:m.y+m.h/2-150}}
  const calm=async()=>{const p=await free();await page.mouse.click(p.x,p.y);await page.waitForTimeout(80)}
  const frames=async(name,work)=>{
    const times=await frame_times(page,work)
    if(tell(`${view.name} ${name}`,times)>SLOW_MS&&view.alone)report(name,`p95 frame time is ${p95(times).toFixed(1)} ms`)
  }

  await step('start',async()=>{assert(await run.ui(UI.sample).isVisible())})
  await step('sample',async()=>{
    await hit(UI.sample)
    await kept(s=>s.doc.layers.length>10&&s.others.length===2,'the sample opens')
    const s=await saved(), m=await middle(page), z=s.zoom/100
    if(boards(s).some(f=>Math.abs(f.x+f.board.w/2-s.cx)*z+f.board.w*z/2>m.w/2))report('sample','the sample opens with its screens cut off at the sides')
  })
  await step('fit-first',async()=>{await hit([UI.zoom,'适应全部']);await page.waitForTimeout(650)})
  const first=await saved()
  await step('select',async()=>{const p=await spot(TITLE);await page.mouse.click(p.x,p.y)})
  await step('type',async()=>{
    const p=await spot(TITLE)
    await page.mouse.dblclick(p.x,p.y)
    const field=page.getByRole('textbox',{name:'编辑文字'})
    await field.waitFor()
    assert(await field.evaluate(e=>e===document.activeElement),'the words under edit do not have the keyboard')
    const look=await field.evaluate(e=>{const c=getComputedStyle(e);return {size:parseFloat(c.fontSize),weight:+c.fontWeight,color:c.color}})
    if(Math.abs(look.size-p.l.h*p.z)>2)report('type',`a ${(p.l.h*p.z).toFixed(0)} px text turns into ${look.size} px while it is edited`)
    if(look.weight!==p.l.weight)report('type',`words of weight ${p.l.weight} turn ${look.weight} while they are edited`)
    const [r,g,b]=look.color.match(/\d+/g).map(Number)
    if(r+g+b<384)report('type',`white words turn ${look.color} on the dark board while they are edited`)
  })
  await step('typed',async()=>{
    await page.keyboard.press('ControlOrMeta+a');await page.keyboard.type(TYPED,{delay:15});await page.keyboard.press('Enter')
    await kept(s=>layer(s,TYPED),'the new words are kept')
  })
  await step('drag',async()=>{
    const p=await spot(TYPED), y=p.l.y
    await page.mouse.move(p.x,p.y);await page.mouse.down()
    for(let i=1;i<=12;i++)await page.mouse.move(p.x,p.y+i*3)
    await picture('dragging')
    await page.mouse.up()
    const now=await kept(s=>layer(s,TYPED).l.y>y+20,'the words follow the pointer')
    assert(layer(now,TYPED).l.x-p.l.x===0,'a straight drag down also moved it sideways')
  })
  await step('zoom-menu',async()=>{await calm();await hit(UI.zoom)})
  await step('zoom-in',async()=>{
    await hit('放大')
    await kept(s=>s.zoom>first.zoom,'放大 zooms in')
  })
  await step('zoom-wheel',async()=>{
    const m=await middle(page);await page.mouse.move(m.x,m.y)
    // One notch at a time, in and out: the zoom has a limit at both ends.
    await frames('zoom',async()=>{for(let i=0;i<48;i++){await page.mouse.wheel(0,i%12<6?-120:120);await page.waitForTimeout(16)}})
  })
  await step('scroll-pans',async()=>{
    await page.waitForTimeout(650)
    const was=await saved(), m=await middle(page)
    await page.mouse.move(m.x,m.y)
    // What a trackpad sends: many small steps, partly sideways.
    for(let i=0;i<6;i++)await page.mouse.wheel(3,9)
    await page.waitForTimeout(650)
    const now=await saved()
    assert(now.zoom===was.zoom,`two fingers on a trackpad zoom from ${was.zoom}% to ${now.zoom}% instead of moving the canvas`)
    assert(now.cy!==was.cy,'two fingers on a trackpad do nothing')
  })
  await step('pinch-zooms',async()=>{
    await page.waitForTimeout(650)
    const was=await saved()
    await page.keyboard.down('Control');await page.mouse.wheel(0,-60);await page.keyboard.up('Control')
    await page.waitForTimeout(650)
    assert((await saved()).zoom!==was.zoom,'a pinch on the trackpad does nothing to the canvas')
  })
  await step('pan',async()=>{
    await hit(UI.hand)
    await page.waitForTimeout(650)
    const was=await saved(), m=await middle(page)
    await page.mouse.move(m.x,m.y);await page.mouse.down()
    await frames('pan',async()=>{for(let i=0;i<90;i++){await page.mouse.move(m.x+Math.sin(i/9)*160,m.y+Math.cos(i/9)*90-90);await page.waitForTimeout(12)}})
    await page.mouse.up()
    await kept(s=>s.cx!==was.cx||s.cy!==was.cy,'the hand moves the canvas')
    await hit(UI.select)
  })
  await step('fit',async()=>{await hit([UI.zoom,'适应全部']);await page.waitForTimeout(650)})
  await step('layers',async()=>{await hit(UI.layers)})
  await step('add',async()=>{await hit(UI.layers);await hit(UI.add)})
  await step('menu',async()=>{await page.keyboard.press('Escape');await hit(UI.menu)})
  await step('quick-actions',async()=>{await hit('快速操作')})
  await step('shortcuts',async()=>{await page.keyboard.press('Escape');await hit([UI.menu,'快捷键'])})
  await step('files',async()=>{await page.keyboard.press('Escape');await hit(UI.files)})
  await step('properties',async()=>{
    await hit(UI.close)
    const p=await spot(TYPED);await page.mouse.click(p.x,p.y);await hit(UI.more)
  })
  await step('colour',async()=>{await hit('选择颜色')})
  await step('fold',async()=>{await page.keyboard.press('Escape');await calm();await hit(UI.fold)})
  await step('unfold',async()=>{
    const back=page.getByRole('button',{name:'展开',exact:false}).first()
    await back.click({timeout:1500,force:true}).catch(()=>{throw Error('nothing named 展开 brings the chat back')})
  })
  await step('undo-key',async()=>{
    await calm();await page.waitForTimeout(650)
    const was=await saved()
    await page.keyboard.press('Meta+z');await page.waitForTimeout(700)
    const now=await saved()
    if(JSON.stringify(now.doc.layers)===JSON.stringify(was.doc.layers))throw Error('⌘Z does nothing')
  })
  await step('redo-key',async()=>{
    const was=await saved()
    await page.keyboard.press('Shift+Meta+z');await page.waitForTimeout(700)
    if(JSON.stringify((await saved()).doc.layers)===JSON.stringify(was.doc.layers))throw Error('⇧⌘Z does nothing')
  })
  await step('delete-key',async()=>{
    const p=await spot(FREE);await page.mouse.click(p.x,p.y);await page.keyboard.press('Delete')
    await kept(s=>!layer(s,FREE),'Delete removes the selected layer')
    await page.keyboard.press('Meta+z');await kept(s=>layer(s,FREE),'⌘Z brings the layer back')
  })
  await step('space-pan',async()=>{
    const was=await saved(), m=await middle(page)
    await page.keyboard.down('Space');await page.mouse.move(m.x,m.y);await page.mouse.down()
    await page.mouse.move(m.x+60,m.y+40,{steps:4});await page.mouse.up();await page.keyboard.up('Space')
    const now=await kept(s=>s.cy!==was.cy,'Space and a drag move the canvas')
    assert.deepEqual(now.doc.layers,was.doc.layers,'Space and a drag also changed a layer')
    await calm()
  })
  await step('menu-delete',async()=>{
    await page.waitForTimeout(650)
    const was=await saved(), size=boards(was).flatMap(f=>f.board.layers).length
    const p=await spot(FREE);await page.mouse.click(p.x,p.y,{button:'right'});await page.waitForTimeout(400)
    const del=page.getByRole('button',{name:'删除',exact:true})
    assert(await del.count(),'a right click opens no menu, so 删除 is not found there')
    const r=await del.boundingBox();await page.mouse.click(r.x+r.width/2,r.y+r.height/2)
    await kept(s=>JSON.stringify(s)!==JSON.stringify(was)&&boards(s).flatMap(f=>f.board.layers).length===size-1,'删除 in the menu removes the layer')
    await page.keyboard.press('Meta+z');await kept(s=>layer(s,FREE),'⌘Z brings the layer back')
  })
  await step('ask-key',async()=>{
    await page.keyboard.press('Meta+k')
    await page.getByRole('textbox',{name:'搜索命令或图层'}).waitFor({timeout:1500})
    await page.waitForTimeout(200);await page.keyboard.press('Escape');await calm()
  })
  await step('arrow-key',async()=>{
    const p=await spot(FREE);await page.mouse.click(p.x,p.y);await page.keyboard.press('ArrowDown')
    await page.waitForTimeout(650)
    assert(layer(await saved(),FREE).l.y===p.l.y+1,'an arrow key does not move the selected layer')
  })
  await step('undo-to-start',async()=>{
    let back=false
    const same=s=>JSON.stringify(s.doc.layers)===JSON.stringify(first.doc.layers)
    for(let i=0;i<20;i++){
      await hit(UI.menu);await page.waitForTimeout(120)
      if(!await run.ui('撤销').count()){await page.keyboard.press('Escape');break}
      await hit('撤销');await page.waitForTimeout(650)
      if(same(await saved())){back=true;await picture('undone')}
      if(await run.ui(UI.sample).count())break
    }
    assert(back,'undo never comes back to the sample as it was opened')
    if(!await run.ui(UI.sample).count())report('undo-to-start','undoing everything ends on an empty board, not on the start screen')
  })
  await step('redo',async()=>{
    // The start screen has no menu, but the keys still bring the work back.
    for(let i=0;i<48;i++){await page.keyboard.press('Shift+Meta+z');await page.waitForTimeout(40)}
    await kept(s=>layer(s,TYPED),'⇧⌘Z brings the new words back from the start screen')
  })
  if(await run.ui(UI.sample).count())await hit(UI.sample)
  const shown=name=>page.getByRole('button',{name,exact:false})
  const follow=async(name,next)=>{
    // The page itself is a button too, named by all its words. The link is the small one.
    const all=shown(name), n=await all.count()
    let best=null
    for(let i=0;i<n;i++){const r=await all.nth(i).boundingBox();if(r&&(!best||r.height<best.height))best=r}
    if(!best)throw Error(`play: no link named ${name}`)
    await page.mouse.click(best.x+best.width/2,best.y+best.height/2)
    await shown(next).first().waitFor({timeout:2500})
  }
  await step('play',async()=>{
    await hit(UI.play);await run.ui(UI.leave).waitFor()
    const all=await page.evaluate(()=>[...document.querySelectorAll('#access button')].map(b=>{const r=b.getBoundingClientRect();return {x:r.x+r.width/2,h:r.height}}))
    const at=all.sort((a,b)=>b.h-a.h)[0].x
    if(Math.abs(at-view.viewport.width/2)>8)report('play',`the page is not in the middle (its centre is at ${Math.round(at)} of ${view.viewport.width} px)`)
  })
  await step('play-second',async()=>{await follow('立即报名','报名昵称')})
  await step('play-third',async()=>{await follow('确认报名','周五见')})
  await step('play-back',async()=>{await follow('回到首页','滨江公园北门集合')})
  await step('leave',async()=>{await page.keyboard.press('Escape');await run.ui(UI.play).waitFor({timeout:2500})})
  await step('export-menu',async()=>{await hit(UI.export)})
  await step('export',async()=>{
    const [file]=await Promise.all([page.waitForEvent('download'),hit('分享演示网页')])
    const to=path.join(app.temp,view.name+'.html')
    await file.saveAs(to)
    const web=await ctx.newPage(), wrong=[]
    web.setDefaultTimeout(4000)
    web.on('pageerror',e=>wrong.push(String(e)));web.on('console',m=>{if(m.type()==='error')wrong.push(m.text())})
    try{
      await web.goto(pathToFileURL(to).href)
      await picture('web-first',web)
      const wide=await web.evaluate(()=>document.documentElement.scrollWidth-innerWidth)
      if(wide>0)report('export',`the web page is ${wide} px wider than the window`)
      for(const [name,shot] of [['确认报名','web-second'],['报名成功','web-third']]){
        await web.click('section:visible [data-action=navigate]')
        assert.equal(await web.textContent('#name'),name)
        await picture(shot,web)
      }
      assert.deepEqual(wrong,[],'the web page has errors')
    }finally{await web.close()}
  })
  await step('ask-offline',async()=>{
    // A request typed without an assistant must not vanish.
    await calm()
    const box=page.getByRole('textbox',{name:/描述(你想要的)?页面/}).first()
    await box.click();await page.keyboard.type('把按钮改大一点',{delay:10});await page.keyboard.press('Enter')
    await page.waitForTimeout(300)
    const text=await page.evaluate(()=>[...document.querySelectorAll('#access input')].map(i=>i.value).join('\n'))
    if(!text.includes('把按钮改大一点'))report('ask-offline','the request is gone from the box although no assistant is connected')
  })
  await step('after-reload',async()=>{
    await page.waitForTimeout(700);const was=await saved()
    await page.reload();await page.waitForFunction(()=>document.querySelector('#access button'))
    assert.equal((await saved()).doc.layers.length,was.doc.layers.length)
  })
  for(const err of new Set(errors))report('console',err)
  await ctx.close()
  return found
}

// Twenty-four full screens, as after a few rounds with an assistant. Only its speed matters.
async function heavy(app,out){
  const run=await app.page_of({deviceScaleFactor:2}), {page,hit,kept}=run
  await hit(UI.sample)
  const s=await kept(s=>s.others.length===2,'the sample opens')
  const all=boards(s)
  for(let i=3;i<24;i++)all.push({id:i+1,x:(i%8)*470,y:Math.floor(i/8)*950,board:JSON.parse(JSON.stringify(all[i%3].board))})
  Object.assign(s,{others:all.slice(1),next_id:25,cx:1840,cy:1370,zoom:30})
  await page.addInitScript(([key,d])=>localStorage.setItem(key,d),[KEY,JSON.stringify(s)])
  await page.reload();await page.waitForFunction(()=>document.querySelector('#access button'))
  await page.waitForTimeout(400)
  const m=await middle(page), found=[]
  await page.mouse.move(m.x,m.y)
  const zoom=await frame_times(page,async()=>{for(let i=0;i<36;i++){await page.mouse.wheel(0,i%12<6?-120:120);await page.waitForTimeout(16)}})
  await hit(UI.hand)
  await page.mouse.move(m.x,m.y);await page.mouse.down()
  const pan=await frame_times(page,async()=>{for(let i=0;i<60;i++){await page.mouse.move(m.x+i*3,m.y-i*2);await page.waitForTimeout(12)}})
  await page.mouse.up()
  await page.screenshot({path:path.join(out,'24-screens.png')})
  for(const [name,times] of [['zoom',zoom],['pan',pan]])if(tell('24 screens '+name,times)>SLOW_MS)found.push({view:'24 screens',line:`${name}: p95 frame time is ${p95(times).toFixed(1)} ms`})
  await run.ctx.close()
  return found
}

async function main(){
  const out=process.env.OUT||await fs.mkdtemp(path.join(os.tmpdir(),'bc-walk-'))
  await fs.mkdir(out,{recursive:true})
  const app=await open_app(), began=Date.now()
  let found=[]
  try{
    // The first one alone, so its frame times are its own. The rest together, to be quick.
    const views=process.env.VIEW?VIEWS.filter(v=>v.name===process.env.VIEW):VIEWS
    found=await walk(app,views[0],out)
    if(!process.env.VIEW)found.push(...await heavy(app,out))
    for(const more of await Promise.all(views.slice(1).map(v=>walk(app,v,out))))found.push(...more)
  }finally{await app.close()}
  console.log(`${Math.round((Date.now()-began)/1000)} s, pictures in ${out}`)
  const lines=new Map()
  for(const f of found)lines.set(f.line,[...(lines.get(f.line)||[]),f.view])
  for(const [line,where] of lines)console.log(`PROBLEM ${line}  [${where.length===VIEWS.length?'everywhere':where.join(', ')}]`)
  if(found.length)process.exitCode=1
  else console.log('Walkthrough OK')
}
main().catch(err=>{console.error(err);process.exitCode=1})
