// Compares what the app draws with what a browser draws of its exports. Needs playwright-core and CHROMIUM.
// For every page: how many pixels in a thousand differ by more than 24 of 255, how far off the page is on average,
// and the 40-point fields that differ most. Writes ID.svg.png, ID.html.png and ID.*.diff.png beside the app's pictures.
const {chromium}=require('playwright-core'),fs=require('fs'),dir=process.argv[2];
(async()=>{
  const b=await chromium.launch({executablePath:process.env.CHROMIUM});
  const judge=await b.newPage();
  const page=await b.newPage({viewport:{width:1440,height:900},deviceScaleFactor:2});
  const pick=(a,b)=>judge.evaluate(async([a,b])=>{
    const read=async s=>{const i=new Image();i.src='data:image/png;base64,'+s;await i.decode();return i};
    const [x,y]=[await read(a),await read(b)],w=y.width,h=y.height;
    const of=i=>{const c=document.createElement('canvas');c.width=w;c.height=h;const g=c.getContext('2d');g.drawImage(i,0,0);return g.getImageData(0,0,w,h).data};
    const [p,q]=[of(x),of(y)],out=document.createElement('canvas');out.width=w;out.height=h;
    const g=out.getContext('2d'),d=g.createImageData(w,h),spots={};let far=0,sum=0;
    for(let i=0;i<p.length;i+=4){
      const n=Math.max(Math.abs(p[i]-q[i]),Math.abs(p[i+1]-q[i+1]),Math.abs(p[i+2]-q[i+2]));
      sum+=n;d.data[i]=d.data[i+1]=d.data[i+2]=255-Math.min(255,n*2);d.data[i+3]=255;
      if(n>24){far++;const k=i/4,s=Math.floor(k%w/80)*40+','+Math.floor(k/w/80)*40;spots[s]=(spots[s]||0)+1}
    }
    g.putImageData(d,0,0);
    return {far:far*1000/(w*h),mean:sum/(w*h),spots:Object.entries(spots).sort((a,b)=>b[1]-a[1]).slice(0,5).map(e=>e.join(':')).join(' '),picture:out.toDataURL().split(',')[1]};
  },[a,b].map(v=>v.toString('base64')));
  for(const f of fs.readdirSync(dir).filter(f=>f.endsWith('.app.png')).sort()){
    const id=f.slice(0,-8),[file,frame]=id.split('-'),svg=fs.readFileSync(`${dir}/${id}.svg`,'utf8');
    const [,w,h]=svg.match(/width='(\d+)' height='(\d+)'/).map(Number),clip={x:0,y:0,width:Math.min(w,1440),height:Math.min(h,900)};
    const drawn=fs.readFileSync(`${dir}/${f}`);
    for(const kind of ['svg','html']){
      if(kind==='svg')await page.setContent('<style>body{margin:0}svg{display:block}</style>'+svg);
      else{
        await page.goto(`file://${fs.realpathSync(dir)}/${file}.html`);
        const there=await page.evaluate(id=>{const s=document.querySelector(`section[data-frame="${id}"]`);if(!s)return false;s.hidden=false;s.style.transform='none';document.body.replaceChildren(s);document.body.style.display='block';return true},frame);
        if(!there){console.log(id,kind,'is not in the export');continue}
      }
      const shot=await page.screenshot({clip,path:`${dir}/${id}.${kind}.png`});
      const r=await pick(drawn,shot);
      fs.writeFileSync(`${dir}/${id}.${kind}.diff.png`,Buffer.from(r.picture,'base64'));
      console.log(id.padEnd(8),kind.padEnd(5),`far ${r.far.toFixed(2).padStart(7)} of 1000   mean ${r.mean.toFixed(3).padStart(7)}   ${r.spots}`);
    }
  }
  await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
