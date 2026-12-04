/* Standalone, offline export: no DOM screenshot, search filters or controls. */
window.AFIExportPNG = async function(clubs){
  const rows=clubs.slice().sort((a,b)=>Number(a.score)-Number(b.score)||String(a.name).localeCompare(String(b.name),'ru')||a.id-b.id);
  if(!rows.length)throw Error('Нет клубов для экспорта');
  if(document.fonts?.ready)await document.fonts.ready;
  const canvas=document.createElement('canvas'), ctx=canvas.getContext('2d');
  const font=(size,weight=500)=>`${weight} ${size}px system-ui, Arial, sans-serif`;
  const format=n=>Number(n||0).toFixed(2), added=n=>Number(n)===0?'—':(Number(n)>0?'+':'')+format(n);
  ctx.font=font(18,650);
  const nameW=Math.max(310,...rows.map(c=>ctx.measureText(String(c.name)).width+48));
  const widths=[72,nameW,166,166,166], x=[0];widths.forEach(w=>x.push(x.at(-1)+w));
  const W=x.at(-1), header=54, rowH=58, H=header+rows.length*rowH;
  const scale=Math.min(2,8192/W,8192/H,Math.sqrt(24000000/(W*H)));
  canvas.width=Math.ceil(W*scale);canvas.height=Math.ceil(H*scale);ctx.scale(scale,scale);
  ctx.fillStyle='#151e19';ctx.fillRect(0,0,W,H);ctx.fillStyle='#101714';ctx.fillRect(0,0,W,header);
  function text(s,xx,yy,color,size,weight,align='left'){ctx.font=font(size,weight);ctx.fillStyle=color;ctx.textAlign=align;ctx.textBaseline='middle';ctx.fillText(String(s),xx,yy)}
  ['#','КЛУБ','ИСХОДНЫЕ','НАЧИСЛЕНО','ВСЕГО AFI'].forEach((s,i)=>text(s,i===0?36:i===1?x[i]+24:x[i+1]-24,header/2,'#a6b6ac',13,700,i===0?'center':i===1?'left':'right'));
  const lo=Number(rows[0].score),hi=Number(rows.at(-1).score);
  rows.forEach((c,i)=>{
    const y=header+i*rowH,mid=y+rowH/2,ratio=hi>lo?(Number(c.score)-lo)/(hi-lo):.5;
    if(i%2===1){ctx.fillStyle='#18221d';ctx.fillRect(0,y,W,rowH)}
    ctx.fillStyle='#28362e';ctx.fillRect(0,y,W,1);
    text(i+1,36,mid,'#a6b6ac',16,650,'center');text(c.name,x[1]+24,mid,'#edf3ee',18,650);
    text(format(c.initial_score),x[3]-24,mid,'#b3c2b7',16,500,'right');
    text(added(c.added),x[4]-24,mid,c.added>0?'#ff8b86':c.added<0?'#c5f56a':'#a6b6ac',16,600,'right');
    const best=hi>lo&&ratio<=.25,worst=hi>lo&&ratio>=.75;
    ctx.fillStyle=best?'#283b24':worst?'#3a2526':'#202d24';
    ctx.beginPath();ctx.roundRect(x[5]-124,mid-17,100,34,8);ctx.fill();
    text(format(c.score),x[5]-36,mid,best?'#c5f56a':worst?'#ffaaa4':'#e8f3e7',18,750,'right');
  });
  const blob=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('Не удалось создать PNG')),'image/png'));
  const url=URL.createObjectURL(blob), a=document.createElement('a');a.href=url;a.download='AFI-ranking-'+new Date().toISOString().slice(0,10)+'.png';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
};
