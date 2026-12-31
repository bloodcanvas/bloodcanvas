// The measurement itself: a design against a page with known faults. See README.md for how to run it.
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const os=require('node:os');
const path=require('node:path');
const {measure}=require('./measure.cjs');

const item=(id,css,text,tag='p',more='')=>`<${tag} data-node="${id}" class="item" style="position:absolute;margin:0;border:0;padding:0;font:400 16px/20px sans-serif;white-space:pre;${css}" ${more}>${text}</${tag}>`;
const icon='<svg viewBox="0 0 24 24" width="24" height="24"><circle cx="12" cy="12" r="9" fill="none" stroke="#000" stroke-width="3"/></svg>';
const s1=item('s1/n1','left:20px;top:20px','订单列表')+item('s1/n2','left:20px;top:60px;color:#c00','共 6 条')+
  item('s1/n3','left:20px;top:100px;width:100px;height:40px;background:#080;color:#fff','查看详情','button')+
  item('s1/n4','left:200px;top:20px;width:24px;height:24px',icon,'div').replace('class="item"','class="item icon"');
const s2=item('s2/n1','left:20px;top:20px','订单详情 A-1')+item('s2/n2','left:20px;top:100px','返回上一页','button');
const data={start:'s1',screens:[{id:'s1',name:'列表',width:400,height:300,nodes:[{id:'s1/n3',box:[20,100,100,40]}]},
  {id:'s2',name:'详情',width:400,height:300,nodes:[{id:'s2/n2',box:[20,100,100,20]}]}],
  interactions:[{id:'i1',node:'s1/n3',action:'navigate',to:'s2'},{id:'i2',node:'s2/n2',action:'back'}]};
const design=`<!doctype html><meta charset="utf-8"><main><div id="sheet">
<section data-screen="s1" style="position:absolute;width:400px;height:300px;background:#fff">${s1}</section>
<section hidden data-screen="s2" style="position:absolute;width:400px;height:300px;background:#fff">${s2}</section></div></main>
<script type="application/json" id="design-handoff">${JSON.stringify(data)}</script>`;
const site=(one,two,script)=>`<!doctype html><meta charset="utf-8"><style>body{margin:0}</style><div id="a">${one}</div><div id="b" hidden>${two}</div><script>${script}</script>`;
const links=`const a=document.querySelector('#a'),b=document.querySelector('#b');const go=x=>{a.hidden=x;b.hidden=!x};
a.querySelector('button')?.addEventListener('click',()=>go(true));b.querySelector('button').onclick=()=>go(false)`;

(async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bc-measure-'));
  try{
    const run=async(name,html)=>{
      const root=path.join(dir,name);await fs.mkdir(root);
      await fs.writeFile(path.join(root,'index.html'),html);await fs.writeFile(path.join(root,'design.html'),design);
      return measure(path.join(root,'design.html'),root,path.join(root,'out'));
    };
    // A page that remembers what was pressed: every look at it starts as a new visitor.
    const same=await run('same',site(s1,s2,links+";if(localStorage.seen)go(true);a.querySelector('button').addEventListener('click',()=>localStorage.seen=1)"));
    assert.deepEqual(same.total,{texts:5,missing:0,extra:0,colour:0,size:0,weight:0,place:0,parts:1,partsMissing:0,links:2,linksWork:2,realControls:2,shift:0,off:0,mean:0});
    // Words split over elements are the same words. A colour, a size, a place, an icon and a link are wrong,
    // so nobody gets to the second page and its two texts are missing.
    const bad=await run('bad',site(
      item('','left:20px;top:20px;font-size:20px','订单<b style="font-weight:400">列表</b>')+item('','left:20px;top:60px','共 6 条')+
      item('','left:80px;top:160px;width:100px;font-size:16px;line-height:40px;text-align:center','查看详情','div')+item('','left:20px;top:240px','多出来的话'),s2,links));
    const t=bad.total;
    assert.deepEqual([t.missing,t.extra,t.colour,t.size,t.place,t.partsMissing],[2,1,2,1,1,1]);
    assert.deepEqual([t.linksWork,t.realControls],[0,0]);
    assert.equal(bad.screens.find(s=>s.id==='s2').reached,false);
    assert(t.off>0&&t.mean>0);
    // 「查看详情」 is 60 to the right and 60 down, two texts of that page stand where they should.
    assert(Math.abs(t.shift-Math.hypot(60,60)/3)<3);
    console.log('measure: ok');
  }finally{await fs.rm(dir,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exit(1)});
