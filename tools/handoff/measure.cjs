// How near a built page is to its design. See README.md.
//   node tools/handoff/measure.cjs DESIGN.html SITE_FOLDER OUT_FOLDER
// Both sides are read the same way: from the page a browser shows. Nothing trusts what the assistant said about its work.
const fs=require('node:fs/promises');
const http=require('node:http');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright-core');

const TYPES={'.html':'text/html;charset=utf-8','.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.svg':'image/svg+xml','.png':'image/png','.json':'application/json'};
// A difference a person sees: 8 page pixels of place, 16 of 255 in one part of a colour.
const PLACE=8,COLOUR=16;

function serve(root){
  const server=http.createServer(async(req,res)=>{
    const name=path.normalize(decodeURIComponent(new URL(req.url,'http://x').pathname));
    const file=path.join(root,name.endsWith('/')?name+'index.html':name);
    try{const body=await fs.readFile(file);res.writeHead(200,{'content-type':TYPES[path.extname(file)]||'application/octet-stream'});res.end(body)}
    catch{res.writeHead(404);res.end()}
  });
  return new Promise(done=>server.listen(0,'127.0.0.1',()=>done(server)));
}

// Runs in the page: every character that is shown, without spaces, with its place and look.
function shown(selector){
  const root=document.querySelector(selector),chars=[];
  const rgb=(value,alpha)=>{
    const c=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
    c.fillStyle='#fff';c.fillRect(0,0,1,1);c.globalAlpha=alpha;c.fillStyle=value;c.fillRect(0,0,1,1);
    return [...c.getImageData(0,0,1,1).data].slice(0,3);
  };
  const look=(el,style)=>{
    let alpha=1;for(let e=el;e;e=e.parentElement)alpha*=+getComputedStyle(e).opacity;
    return {colour:rgb(style.color,alpha),size:parseFloat(style.fontSize),weight:+style.fontWeight||400};
  };
  let node=0;
  const add=(text,style,boxes)=>{node++;[...text].forEach((ch,i)=>{if(ch.trim()&&boxes[i])chars.push({ch,node,box:boxes[i],...style})})};
  const walk=document.createTreeWalker(root,NodeFilter.SHOW_ELEMENT|NodeFilter.SHOW_TEXT);
  for(let n=walk.nextNode();n;n=walk.nextNode()){
    if(n.nodeType===1){
      if(!/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName)||/^(checkbox|radio|hidden|range|file)$/.test(n.type)||!n.checkVisibility({opacityProperty:true,visibilityProperty:true}))continue;
      const text=n.tagName==='SELECT'?(n.selectedOptions[0]?.text||''):n.value||n.placeholder||'';
      const style=getComputedStyle(n,n.tagName!=='SELECT'&&!n.value?'::placeholder':null),b=n.getBoundingClientRect();
      const own=getComputedStyle(n),left=b.left+parseFloat(own.paddingLeft)+parseFloat(own.borderLeftWidth);
      const ink=document.createElement('canvas').getContext('2d');ink.font=own.font;
      const box=[left,b.top,left+ink.measureText(text).width,n.tagName==='TEXTAREA'?b.top+2*parseFloat(own.paddingTop)+parseFloat(own.fontSize)*1.2:b.bottom];
      add(text,{...look(n,style),size:parseFloat(own.fontSize)},[...text].map(()=>box));
      continue;
    }
    const el=n.parentElement;
    if(!n.data.trim()||/^(SCRIPT|STYLE|NOSCRIPT|OPTION|TITLE|TEXTAREA)$/.test(el.tagName)||!el.checkVisibility({opacityProperty:true,visibilityProperty:true}))continue;
    const range=document.createRange(),boxes=[];let at=0;
    for(const ch of n.data){range.setStart(n,at);at+=ch.length;range.setEnd(n,at);const b=range.getBoundingClientRect();boxes.push(b.width>0&&b.height>0&&b.right>0?[b.left,b.top,b.right,b.bottom]:null)}
    // Text only for screen readers is not shown.
    const own=el.getBoundingClientRect();if(own.width<=1&&own.height<=1)continue;
    add(n.data,look(el,getComputedStyle(el)),boxes);
  }
  return chars;
}

const around=chars=>chars.reduce((a,{box:b})=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[2],b[2]),Math.max(a[3],b[3])],[1e9,1e9,-1e9,-1e9]);
const words=chars=>{const out=[];for(const c of chars){if(out.at(-1)?.node===c.node)out.at(-1).chars.push(c);else out.push({node:c.node,chars:[c]})}
  return out.map(w=>({text:w.chars.map(c=>c.ch).join(''),box:around(w.chars),first:w.chars[0]}))};
const middle=b=>[(b[0]+b[2])/2,(b[1]+b[3])/2];

// Each text of the design with the nearest same characters in the built page, long texts first.
function pair(design,built){
  const line=built.map(c=>c.ch).join('');
  const starts=[];built.forEach((c,i)=>{for(let k=0;k<c.ch.length;k++)starts.push(i)});
  const used=new Set(),found=new Map();
  for(const word of [...design].sort((a,b)=>b.text.length-a.text.length)){
    let best=null;
    for(let at=line.indexOf(word.text);at>=0;at=line.indexOf(word.text,at+1)){
      const from=starts[at],to=starts[at+word.text.length-1]+1;
      let free=true;for(let i=from;i<to;i++)if(used.has(i))free=false;
      if(!free)continue;
      const box=around(built.slice(from,to)),a=middle(box),b=middle(word.box);
      // "1" inside a date is not the "1" of a page number, unless nothing else is there.
      const whole=(from===0||built[from-1].node!==built[from].node)&&(to===built.length||built[to].node!==built[to-1].node);
      const cost=Math.hypot(a[0]-b[0],a[1]-b[1])+(whole?0:word.text.length<3?400:30);
      if(!best||cost<best.cost)best={from,to,box,cost,first:built[from]};
    }
    if(best){for(let i=best.from;i<best.to;i++)used.add(i);found.set(word,best)}
  }
  const extra=words(built.filter((c,i)=>!used.has(i))).filter(w=>/[\p{L}\p{N}]/u.test(w.text));
  return {found,extra,used:used.size};
}

function likeness(design,built){
  const {used}=pair(design,built),all=design.reduce((n,w)=>n+[...w.text].length,0);
  return 2*used/Math.max(1,all+built.length);
}

// Runs in an empty page: two pictures, pixel by pixel.
async function differ({a,b,parts}){
  const read=async(data)=>{const i=new Image();i.src='data:image/png;base64,'+data;await i.decode();
    const c=new OffscreenCanvas(i.width,i.height),x=c.getContext('2d');x.drawImage(i,0,0);return x.getImageData(0,0,i.width,i.height)};
  const [p,q]=[await read(a),await read(b)];
  let off=0,sum=0;const n=p.width*p.height;
  for(let i=0;i<p.data.length;i+=4){
    const d=[0,1,2].map(k=>Math.abs(p.data[i+k]-q.data[i+k])),m=Math.max(...d);sum+=(d[0]+d[1]+d[2])/3;if(m>32)off++;
  }
  // An icon or a picture is missing where the design has ink and the page has one flat colour.
  const lively=(im,[l,t,r,u],room)=>{
    let low=[255,255,255],high=[0,0,0];
    for(let y=Math.max(0,Math.floor(t-room));y<Math.min(im.height,u+room);y++)for(let x=Math.max(0,Math.floor(l-room));x<Math.min(im.width,r+room);x++)
      for(let k=0;k<3;k++){const v=im.data[(y*im.width+x)*4+k];low[k]=Math.min(low[k],v);high[k]=Math.max(high[k],v)}
    return Math.max(...high.map((h,k)=>h-low[k]));
  };
  const seen=parts.filter(b=>lively(p,b.box,0)>40);
  return {off:off/n,mean:sum/n,parts:seen.length,gone:seen.filter(b=>lively(q,b.box,6)<=40).map(b=>b.id)};
}

async function measure(designFile,root,out){
  await fs.mkdir(out,{recursive:true});
  const server=await serve(path.resolve(root)),home=`http://127.0.0.1:${server.address().port}/index.html`;
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM||undefined});
  try{
    const page=await browser.newPage();
    await page.goto(pathToFileURL(path.resolve(designFile)).href);
    const data=JSON.parse(await page.textContent('#design-handoff'));
    const wanted=new Map();
    for(const s of data.screens){
      await page.setViewportSize({width:s.width,height:s.height});
      // The design at its own size, without the player around it.
      await page.evaluate(id=>{
        const own=document.querySelector(`section[data-screen="${id}"]`).cloneNode(true);own.hidden=false;own.id='own';
        own.style.position='fixed';own.style.zIndex=9;own.style.transform='none';own.style.left=own.style.top=0;
        document.querySelector('#own')?.remove();document.body.append(own)},s.id);
      const picture=await page.screenshot({path:path.join(out,s.id+'-design.png')});
      const parts=await page.$$eval('#own .icon,#own .image,#own .path',els=>els.map(e=>{const b=e.getBoundingClientRect();return {id:e.dataset.node,box:[b.left,b.top,b.right,b.bottom]}}));
      wanted.set(s.id,{...s,words:words(await page.evaluate(shown,'#own')),picture,parts});
    }
    const inside=(b,[x,y,w,h])=>{const [mx,my]=middle(b);return mx>=x&&mx<=x+w&&my>=y&&my<=y+h};
    const nodes=new Map(data.screens.flatMap(s=>s.nodes.map(n=>[n.id,{...n,screen:s.id}])));
    const errors=[];
    let site;
    const settle=()=>site.waitForTimeout(450);
    const now=async()=>{
      const chars=await site.evaluate(shown,'body');let best=['',0];
      for(const [id,s] of wanted){const n=likeness(s.words,chars);if(n>best[1])best=[id,n]}
      return best[1]>.5?best[0]:'';
    };
    // Presses what stands for a layer of the design and says whether it is a real control.
    const press=async id=>{
      const node=nodes.get(id),s=wanted.get(node.screen),chars=await site.evaluate(shown,'body');
      const {found}=pair(s.words,chars),mid=middle([node.box[0],node.box[1],node.box[0]+node.box[2],node.box[1]+node.box[3]]);
      const label=s.words.filter(w=>inside(w.box,node.box)&&found.has(w)).map(w=>middle(found.get(w).box))
        .sort((a,b)=>Math.hypot(a[0]-mid[0],a[1]-mid[1])-Math.hypot(b[0]-mid[0],b[1]-mid[1]))[0];
      const [x,y]=label||mid;
      const real=await site.evaluate(([x,y])=>!!document.elementFromPoint(x,y)?.closest('a[href],button'),[x,y]);
      await site.mouse.click(x,y);await settle();
      return real;
    };
    // Each time a new visitor, so what one press leaves behind does not change the next page.
    const open=async(way,size)=>{
      await site?.context().close();
      site=await (await browser.newContext({viewport:{width:size.width,height:size.height}})).newPage();
      site.on('pageerror',e=>errors.push(String(e)));
      site.setDefaultTimeout(5000);
      await site.goto(home);await settle();
      for(const id of way)await press(id);
    };
    const ways=new Map([[data.start,[]]]);
    for(const id of ways.keys())for(const i of data.interactions)
      if(i.action==='navigate'&&nodes.get(i.node).screen===id&&!ways.has(i.to))ways.set(i.to,[...ways.get(id),i.node]);
    const links=[];
    for(const i of data.interactions){
      const from=nodes.get(i.node).screen,way=ways.get(from);
      await open(way,wanted.get(from));
      const before=await now(),real=before===from&&await press(i.node),after=before===from?await now():'';
      const to=i.action==='navigate'?i.to:i.action==='back'&&way.length?nodes.get(way.at(-1)).screen:data.start;
      links.push({id:i.id,from,to,after,real,works:after===to});
    }
    const screens=[];
    for(const [id,s] of wanted){
      await open(ways.get(id)||[],s);
      const at=await now(),reached=at===id;
      const picture=await site.screenshot({path:path.join(out,id+'-built.png'),animations:'disabled'});
      // Of a page nobody can get to, every word is missing. What is seen instead says nothing about it.
      const chars=reached?await site.evaluate(shown,'body'):[],{found,extra}=pair(s.words,chars);
      const row={id,name:s.name,reached,texts:s.words.length,missing:[],extra:extra.map(w=>w.text),colour:[],size:[],weight:[],place:[],shifts:[]};
      for(const w of s.words){
        const f=found.get(w);if(!f){row.missing.push(w.text);continue}
        if(w.first.colour.some((c,k)=>Math.abs(c-f.first.colour[k])>COLOUR))row.colour.push([w.text,w.first.colour,f.first.colour]);
        if(Math.abs(w.first.size-f.first.size)>.5)row.size.push([w.text,w.first.size,f.first.size]);
        if(Math.abs(w.first.weight-f.first.weight)>=100)row.weight.push([w.text,w.first.weight,f.first.weight]);
        const a=w.box,b=f.box,dx=[b[0]-a[0],b[2]-a[2],(b[0]+b[2]-a[0]-a[2])/2].sort((p,q)=>Math.abs(p)-Math.abs(q))[0],dy=(b[1]+b[3]-a[1]-a[3])/2;
        row.shifts.push([w.text,+dx.toFixed(1),+dy.toFixed(1)]);
        if(Math.abs(dx)>PLACE||Math.abs(dy)>PLACE)row.place.push([w.text,Math.round(dx),Math.round(dy)]);
      }
      const d=await page.evaluate(differ,{a:s.picture.toString('base64'),b:picture.toString('base64'),parts:s.parts});
      Object.assign(row,{parts:d.parts,partsMissing:d.gone,off:d.off,mean:d.mean,
        height:await site.evaluate(()=>document.documentElement.scrollHeight),wide:await site.evaluate(()=>document.documentElement.scrollWidth>innerWidth)});
      screens.push(row);
    }
    const sum=key=>screens.reduce((n,s)=>n+(Array.isArray(s[key])?s[key].length:s[key]),0),mean=key=>+(100*sum(key)/screens.length).toFixed(2);
    const total={};for(const key of ['texts','missing','extra','colour','size','weight','place','parts','partsMissing'])total[key]=sum(key);
    const shifts=screens.flatMap(s=>s.shifts.map(([,x,y])=>Math.hypot(x,y)));
    Object.assign(total,{links:links.length,linksWork:links.filter(l=>l.works).length,realControls:links.filter(l=>l.real).length,
      shift:+(shifts.reduce((a,b)=>a+b,0)/Math.max(1,shifts.length)).toFixed(2),off:mean('off'),mean:+(mean('mean')/100).toFixed(2)});
    const result={total,screens,links,errors};
    await fs.writeFile(path.join(out,'measure.json'),JSON.stringify(result,null,1));
    return result;
  }finally{await browser.close();server.close()}
}

module.exports={measure};
if(require.main===module){
  const [design,site,out]=process.argv.slice(2);
  if(!out){console.error('node measure.cjs DESIGN.html SITE_FOLDER OUT_FOLDER');process.exit(2)}
  measure(design,site,out).then(r=>{
    console.log(JSON.stringify(r.total));
    for(const s of r.screens)if(!s.reached)console.log('not reached: '+s.id);
    for(const e of r.errors)console.log('page error: '+e);
  }).catch(e=>{console.error(e);process.exit(1)});
}
