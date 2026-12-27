'use strict'
bindLanguage(changeLanguage)
const $=id=>document.getElementById(id), el=(tag,text,cls='')=>{let x=document.createElement(tag);x.textContent=text;x.className=cls;return x}
const keys=new Map()
const consoleHeaders={'X-AgentPier-Console':'1'}
const names = {}
function labelNames(){Object.assign(names, {succeeded:tr('成功'),failed:tr('失败'),running:tr('执行中'),dispatch:tr('派发中'),queued:tr('排队中'),expired:tr('已超时'),error:tr('异常'),pending:tr('待上报'),sent:tr('已发送'),off:tr('未开启')})}
labelNames()
const stamp=t=>t?new Date(t*1000).toLocaleString(locale,{hour12:false}):'—'
let overview,info,tasks=[],runs=[],nodes=[],installed=[],defaults={},active,pin,editing,view,rid,timer,watch=0
const text=(id,v)=>{$(id).textContent=v},val=id=>$(id).value.trim(),badge=(s,style='')=>el('span',s,'badge '+style)
function notify(msg,error=false){if(drawer.open){toast(msg);return}$('message').hidden=false;$('message').className=error?'error':'';text('message',msg)}
function guard(fn){return async function(e){
 e?.preventDefault()
 if(this.busy)return
 this.busy=true
 const button=this.tagName==='FORM'?this.querySelector('button.primary'):this
 button.disabled=true;$('message').hidden=true
 try{await fn()}catch(err){notify(err.message,true)}finally{button.disabled=false;this.busy=false}
}}
function on(id,fn){$(id).onclick=guard(fn)}
function btn(title,fn){let x=el('button',title,'action');x.onclick=guard(fn);return x}
function entry(parent,title,sub,...rest){
 const r=el('div','','entry'),left=el('div','');left.append(el('b',title),el('small',sub));r.append(left,...rest);$(parent).append(r)
}
function options(id,items){$(id).replaceChildren(...items.map(x=>new Option(x,x)))}
function empty(id,desc){$(id).replaceChildren(el('p',desc))}
async function api(path,body,nonce){
 const headers={...consoleHeaders}
 if(body)headers['Content-Type']='application/json'
 if(nonce)headers['Idempotency-Key']=nonce
 const r=await fetch(path,{headers,method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,cache:'no-store'})
 if(!r.ok&&path==='/console/evaluation'&&r.status===400)throw Error(tr('请核对样本格式、授权范围和实验状态。'))
 if(!r.ok)throw Error(({400:tr('请核对网址、配置和摘要。运行期间不能修改重试上限。'),401:tr('工作空间未启用。'),403:tr('请求被拒绝，请从平台工作台访问。'),409:tr('版本或请求冲突，请刷新核对。'),503:tr('外部连接暂时不可用，请检查服务后重试。')})[r.status]||tr('请求未完成，请刷新重试。'))
 return r.json()
}

const drawer=$('drawer')
const shapes={
 dashboard:'M3 3h7v8H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 15h7v6H3z',
 layers:'m12 3 10 5-10 5L2 8z M2 12l10 5 10-5 M2 16l10 5 10-5',
 task:'M8 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2 M9 3h6v4H9z M8 14l2.5 2.5L16 11',
 chart:'M2 12h4l3-8 5 16 3-8h5',
 plug:'M15 2v5M9 2v5M5 7h14M6 7v4a6 6 0 0 0 12 0V7M12 17v5',
 cpu:'M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3m7 4h-3m3 6h-3M9 22v-3m6 3v-3M2 9h3m-3 6h3',
 panel:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM9 4v16',
 next:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',right:'M4 12h16m-6-6 6 6-6 6',search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
 plus:'M5 12h14M12 5v14',x:'M6 6l12 12M6 18 18 6',check:'m5 12 4 4L19 6',
 doc:'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9L14 3ZM14 3v6h6M8 13h8M8 17h5',
 globe:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM2 12h20M12 2q-9 10 0 20 9-10 0-20',
 link:'M10 13a5 5 0 0 0 7.5 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7.5 0l-3 3a5 5 0 0 0 7 7l2-2',
 bars:'M4 20v-6m5 6V5m5 15V9m5 11V3',clock:'M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0ZM12 6v6l4 2',
 play:'M7 4.8a.8.8 0 0 1 1.2-.7l12 7.2a.8.8 0 0 1 0 1.4l-12 7.2a.8.8 0 0 1-1.2-.7Z',api:'m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
 edit:'m15 5 4 4M4 20l5-1L21 7l-4-4L5 15Z',copy:'M9 9h12v12H9zM5 15H3V3h12v2',
 help:'M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 5 2.2C12 12.5 12 13 12 14M12 17v.25',
 up:'M12 20V4m-6 6 6-6 6 6',retry:'M3 4v6h6M3.5 10a9 9 0 1 1 1 7',
 pin:'m15 3 6 6-4 1-4 5-1 4-7-7 4-1 5-4zM8 16l-5 5',
 star:'m12 2 3 6.6 7 1-5 5 1.2 7-6.2-3.4-6.2 3.4 1.2-7-5-5 7-1Z',
 arrow:'M5 16 16 5M6 5h10v10',file:'M3 6h7l2 2h9v12H3Z',
 filter:'M4 7h4m4 0h8M4 17h8m4 0h4M8 5h4v4H8zM12 15h4v4h-4z',
 message:'M20 4H4a1 1 0 0 0-1 1v13l5-3h12a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1ZM7 8h10M7 11h6'
}
const ic=(key,size=17)=>`<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"><path d="${shapes[key]}"/></svg>`
const esc=v=>String(v??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]))
const icon=(act,label,key,cls='icon')=>`<button class="${cls}" data-act="${act}" title="${esc(label)}" aria-label="${esc(label)}">${ic(key,cls==='play'?15:17)}</button>`

const pages = {}
function labelPages(){Object.assign(pages, {home:[tr('工作台'),'dashboard'],skills:[tr('Skill 版本库'),'layers'],tasks:[tr('任务管理'),'task'],runs:[tr('运行记录'),'chart'],datasets:[tr('数据集'),'file'],rules:[tr('评估设置'),'filter'],scores:[tr('评分趋势'),'chart'],experiments:[tr('对照实验'),'bars'],reviews:[tr('发布审核'),'task'],mcp:[tr('MCP 接入'),'plug'],env:[tr('运行环境'),'cpu']})}
labelPages()

const sea=Array.from({length:22},(_,i)=>`<path d="M-25 ${110+i*4} Q 30 ${79+i*4} 105 ${124+i*3.4} T 260 ${72+i*6}" fill="none" stroke="#9287ec" opacity=".2"/>`).join('')
$('sea').innerHTML=`<svg viewBox="0 0 220 188"><defs><linearGradient id="sail" x2=".4" y2="1"><stop stop-color="#a399f0"/><stop offset="1" stop-color="#7563dd"/></linearGradient></defs><circle cx="114" cy="72" r="42" fill="#eeebff"/><path d="M0 113 Q28 128 71 111T145 96T220 80V188H0Z" fill="#eeedfc"/><g stroke="#aaa1e9" stroke-linecap="round" fill="none"><path d="M32 60q5-1 8 4 2-6 7-7m5-10q4 0 6 3 2-4 5-4m96 11q5-1 8 4 2-6 7-7"/></g><path d="M72 98 113 39 105 98Z" fill="url(#sail)"/><path d="m111 98 6-49 23 49Z" fill="#b4aaf8"/><path d="M66 102h81l-14 12H78Z" fill="#6a5bcb"/><path d="M0 105Q42 90 104 115T220 103V188H0Z" fill="#f6f7fc"/>${sea}</svg>`
$('serverArrow').innerHTML=ic('next',15);$('x').innerHTML=ic('x',20)
function renderTools(){
 $('tools').innerHTML=`<button class="search" data-act="search" aria-label="${tr('搜索')}">${ic('search',16)}<span class="hide-sm">${tr('搜索任务或 Skill')}</span><kbd class="hide-sm">⌘ K</kbd></button>${icon('help',tr('使用说明'),'help')}`

}
renderTools()
const segment=(id,labels,sel)=>`<div class="segments">${labels.map((v,i)=>`<button type="button" class="${sel==i?'chosen':''}" aria-pressed="${sel==i}" data-act="${id}:${i}">${v}</button>`).join('')}</div>`

const timeString=d=>[d.getHours(),d.getMinutes(),d.getSeconds()].map(i=>('0'+i).slice(-2)).join(':')

function plot(){
 const c=$('chart');if(!c||!c.clientWidth)return
 const a=series(),w=c.clientWidth,h=c.clientHeight-25,limit=Math.max(4,Math.ceil(Math.max(...a)/4)*4),ticks=4,left=31,right=w-10
 const X=i=>left+i*(right-left)/(a.length-1),Y=v=>h-(h-10)*v/limit
 let line='M'+X(0)+' '+Y(a[0])
 for(let i=1;i<a.length;i++){const dx=(X(i)-X(i-1))/3,y=Y(a[i]),last=Y(a[i-1])
 const m=j=>j<1||j>=a.length-1||((a[j]-a[j-1])*(a[j+1]-a[j])<=0)?0:(Y(a[j+1])-Y(a[j-1]))/6
 line+=' C '+(X(i-1)+dx)+' '+(last+m(i-1))+' '+(X(i)-dx)+' '+(y-m(i))+' '+X(i)+' '+y}
 function stamp(i){let d=new Date(overview[period].end*1000-(a.length-1-i)*3600000*(period?6:1));return i===a.length-1?tr('现在'):period?(d.getMonth()+1)+'/'+d.getDate():timeString(d).slice(0,5)}
 const pts=period?[0,4,8,12,16,20,27]:[0,4,8,12,16,20,23]
 c.innerHTML=`<svg width="${w}" height="${h+25}" font-size="11" fill="#9196a8"><defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#8670ff" stop-opacity=".26"/><stop offset="1" stop-color="#8e7bff" stop-opacity=".015"/></linearGradient></defs>
 ${Array.from({length:ticks+1},(_,i)=>{let v=i*limit/ticks,y=Y(v);return `<text x="0" y="${y+4}">${v}</text><path d="M${left} ${y} H${right}" stroke="#e9eaf1" stroke-dasharray="${v?'3 4':'0'}"/>`}).join('')}
 ${pts.filter((v,j)=>w>425||j%2===0).map(i=>`<text x="${X(i)}" text-anchor="${i===0?'start':i===a.length-1?'end':'middle'}" y="${h+21}">${stamp(i)}</text>`).join('')}
 <path d="${line} L${right} ${h} H${left}Z" fill="url(#area)"/><path d="${line}" fill="none" stroke="#7057ef" stroke-width="2.5" stroke-linecap="round"/>
 <circle cx="${right}" cy="${Y(a.at(-1))}" r="8" fill="#e9e4ff"/><circle cx="${right}" cy="${Y(a.at(-1))}" r="4.4" fill="#6b51e8" stroke="white" stroke-width="1.6"/><g id="mark"></g></svg><div id="tip" class="tip" hidden></div>`
 c.onpointermove=e=>{let i=Math.max(0,Math.min(a.length-1,Math.round((e.clientX-c.getBoundingClientRect().left-left)/(right-left)*(a.length-1))))
 $('mark').innerHTML=`<path d="M${X(i)} 6 V${h}" stroke="#b8adfb" stroke-dasharray="4 4"/><circle cx="${X(i)}" cy="${Y(a[i])}" r="5" fill="#735be8" stroke="white" stroke-width="2"/>`
 let tip=$('tip');tip.hidden=false;const end=overview[period].end*1000-(a.length-1-i)*3600000*(period?6:1);const start=end-3600000*(period?6:1);tip.textContent=new Date(start).toLocaleDateString(locale)+' '+timeString(new Date(start)).slice(0,5)+'–'+timeString(new Date(end)).slice(0,5)+' · '+counted(a[i],'次运行');tip.style.left=Math.max(0,Math.min(w-tip.offsetWidth,X(i)-tip.offsetWidth/2))+'px';tip.style.top=(Y(a[i])-10)+'px'}
 c.onpointerleave=()=>{$('mark').innerHTML='';$('tip').hidden=true}
}

function toast(msg){let t=$('toast');(drawer.open?drawer:document.body).appendChild(t);t.textContent=msg;t.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>t.hidden=true,2350)}

const navIds={datasets:'evData',rules:'evRules',scores:'evScores',experiments:'evRuns',reviews:'evReviews',home:'overview',skills:'browse',tasks:'jobs',runs:'history',mcp:'connect',env:'environment'}
const sectionNames={evaluation:'scores',home:'home',catalog:'skills',tasks:'tasks',runs:'runs',mcp:'mcp',env:'env'}
let page='home', returnFocus, period=0, sheetId, taskFilter=0, runFilter=0, taskQuery='', templateFilter=''
$('nav').innerHTML=Object.keys(pages).map(k=>(k==='home'?`<div class="caption">${tr('工作空间')}</div>`:k==='datasets'?`<div class="caption">${tr('评测中心')}</div>`:k==='mcp'?`<div class="caption">${tr('系统')}</div>`:'')+
 '<button id="'+navIds[k]+'">'+ic(pages[k][1],18)+pages[k][0]+'</button>').join('')
function labelActions(){
for(const id of ['start','new'])$(id).innerHTML=ic('plus',16)+tr('新建任务')
$('pins').innerHTML=ic('filter')
$('all').innerHTML=`${tr('全部记录')} `+ic('right',15)
}
labelActions()
function changeLanguage(){
 labelNames()
 labelPages()
 renderTools()
 labelActions()
 for(const [key,id] of Object.entries(navIds))$(id).lastChild.data=pages[key][0]
 document.querySelectorAll('#nav .caption').forEach((node,i)=>{
   node.textContent=tr(['工作空间','评测中心','系统'][i])
 })
 $('message').hidden=true
 $('toast').hidden=true
 if(!view){startDemo();return}
 text('online',tr('服务在线'))
 if(view==='home'){show('home');redraw();return}
 if(view==='evaluation'){evaluation.translate();return}
 $(navIds[page]).click()
}
for(const b of document.querySelectorAll('.heading button, .card button, #offline button'))b.classList.add('action')
document.querySelector('.server').onclick=()=>environment().catch(e=>notify(e.message,true))
function park(){
 if($('deploy').parentNode===$('df'))$('parking').append($('deploy'))
 if(sheetId){
  const section=$(sheetId)
  section.hidden=true
  $('parking').append(section)
  sheetId=null
 }
 $('dc').replaceChildren()
 $('df').replaceChildren()
 clearTimeout(timer);watch++
}
function dismiss(){
 park()
 if(drawer.open)drawer.close()
 document.body.style.overflow=''
 $('toast').hidden=true
 if(returnFocus?.isConnected)returnFocus.focus({preventScroll:true})
}
function panel(title,html='',foot='',modal=false){
 park()
 if(!drawer.open){
  returnFocus=document.activeElement
  drawer.showModal()
  document.body.style.overflow='hidden'
 }
 drawer.className=modal?'modal':'sheet'
 text('dt',title);$('dc').innerHTML=html;$('df').innerHTML=foot
 $('dc').scrollTop=0;$('x').focus({preventScroll:true})
}
function show(id){
 const titles={skillSheet:tr('Skill 详情'),task:tr('任务详情'),settings:tr('配置任务'),detail:tr('运行详情')}
 if(titles[id]){
  panel(titles[id]);sheetId=id;$(id).hidden=false;$('dc').append($(id))
  return
 }
 if(drawer.open)dismiss()
 view=id;page=sectionNames[id]
 for(const s of document.querySelectorAll('#app>section'))s.hidden=s.id!==id
 for(const b of document.querySelectorAll('nav button')){
  b.classList.toggle('active',b.id===navIds[page])
  if(b.id===navIds[page])b.setAttribute('aria-current','page')
  else b.removeAttribute('aria-current')
 }
 $('crumbs').innerHTML=icon('menu',tr('切换导航'),'panel')+`<i class="sep"></i><span class="hide-xs">${tr('工作空间')}</span><span class="hide-xs">`+ic('next',13)+'</span><b>'+pages[page][0]+'</b>'
 document.body.classList.remove('open');$('app').hidden=false;window.scrollTo(0,0)
 document.title=pages[page][0]+' · AgentPier'
}
const picker=(op,title,desc,data)=>'<button class="option" data-act="'+op+'">'+identity(data,title,desc)+ic('next',15)+'</button>'
function templateName(name){
 return ({'atlas-answer':tr('地理知识问答'),'link-report':tr('网页链接解析'),'short-answer':tr('简短问答')})[name]||
 (name.startsWith('pier-version-probe-')?tr('网址解析验证'):name)
}
function taskName(t){
 const title=t.title||templateName(t.name)
 if(t.title && tasks.filter(x=>x.title===title).length===1)return title
 const suffix=tasks.filter(x=>t.title?x.title===title:x.name===t.name&&!x.title).length>1?' · '+t.id.slice(0,5):''
 return title+suffix
}
function identity(t,title,sub){
 const [shape,color]=t.name==='atlas-answer'?['globe','mint']:t.mode==='parse'||t.name.startsWith('pier-version-probe-')?['link','blue']:['doc','violet']
 return '<span class="tile '+color+'">'+ic(shape,20)+'</span><span class="grow"><b class="truncate">'+esc(title)+'</b><small class="truncate">'+esc(sub)+'</small></span>'
}
const stateBadge=r=>'<span class="state '+(r.status==='succeeded'?'ok':r.status==='failed'?'fail':'busy')+'">'+esc(names[r.status]||r.status)+'</span>'
const sourceLabel=r=>{const [shape,title]=({http:['api',tr('HTTP 调用')],manual:['play',tr('手动运行')],timer:['clock',tr('定时触发')],retry:['retry',tr('重试')]})[r.source]||['api',r.source]
 return '<span class="row source">'+ic(shape,15)+esc(title)+'</span>'}
function shortTime(t){
 if(!t)return '—'
 const d=new Date(t*1000),now=new Date()
 return (d.toDateString()===now.toDateString()?`${tr('今天')} `:d.getMonth()+1+'/'+d.getDate()+' ')+timeString(d)
}
function table(items,isTask=false){
 if(!items.length)return '<div class="empty">'+(isTask?tr('暂无匹配的任务'):tr('暂无匹配的运行记录'))+'</div>'
 const cols=isTask?[tr('任务名称'),tr('固定版本'),tr('触发周期'),tr('最近运行'),tr('操作')]:[tr('任务名称'),tr('版本'),tr('运行状态'),tr('触发方式'),tr('耗时'),tr('开始时间'),'']
 const cls=i=>(isTask?['','hide-xs','hide-sm','','']:['','hide-sm','','hide-xs','hide-xs','hide-sm',''])[i]
 const cells=(tag,values)=>values.map((v,i)=>'<'+tag+' class="'+cls(i)+'">'+v+'</'+tag+'>').join('')
 return '<table class="grid '+(isTask?'taskGrid':'runGrid')+'"><colgroup>'+cols.map((_,i)=>'<col class="'+cls(i)+'">').join('')+'</colgroup><thead><tr>'+cells('th',cols)+'</tr></thead><tbody>'+items.map(item=>{
  const t=isTask?item:taskBy(item.task),r=isTask?(t.last_status?{status:t.last_status}:null):item
  const op=isTask?'task:'+t.id:'detail:'+r.id
  const name='<button class="item" data-act="'+op+'">'+identity(t,taskName(t),item.name)+'</button>'
  const version='<button data-act="version:'+item.name+':'+item.remote+'" class="ver" title="'+esc(rev(item)+' · '+comparison(item))+'">v'+esc(item.version)+'</button>'
  const extra=isTask?[!t.interval?tr('手动 / API'):t.due?`${tr('每')} `+t.interval+` ${tr('秒')}`:tr('定时已暂停'),r?stateBadge(r):tr('未运行'),
    '<div class="row">'+(piBlocked(t)?'':icon('edit:'+t.id,tr('配置'),'edit','icon hide-xs'))+icon('run:'+t.id,tr('打开任务'),'play','play')+'</div>']:
    [stateBadge(r),sourceLabel(r),r.ended?Math.max(0,r.ended-r.created).toFixed(2)+' s':'—',shortTime(r.created),r.status==='failed'?'<button class="link" data-act="'+op+`">${tr('详情')}</button>`:'<div class="chev">'+ic('next',16)+'</div>']
  return '<tr data-act="'+op+'">'+cells('td',[name,version,...extra])+'</tr>'
 }).join('')+'</tbody></table>'
}

let receipt
function showReceipt(item){
 receipt=item
 text('receiptName',label(item))
 text('receiptSha',item.sha256)
 $('receipt').hidden=false
 $('receipt').scrollIntoView({block:'nearest'})
}
async function mcp(){
 await sync()
 show('mcp')
 $('receipt').hidden=true
 $('published').replaceChildren()
 const items=installed.filter(i=>i.remote).sort((a,b)=>a.name.localeCompare(b.name)||b.remote-a.remote)
 text('mcpCount',`${tr('Langfuse 托管')} `+counted(items.length,'个版本 · 已核验快照'))
 if(!items.length)empty('published',tr('上传首个 Skill 后在这里核验。'))
 for(const i of items){
  entry('published',label(i),i.sha256.slice(0,16),btn(tr('云端核验'),async()=>{
   $('receipt').hidden=true
   const item=await api('/console/langfuse',{name:i.name,version:i.version,remote:i.remote})
   if(item.sha256!==i.sha256)throw Error(tr('云端摘要与执行快照不一致。'))
   showReceipt(item)
  }))
 }
}
on('connect',mcp)
on('goMcp',mcp)
on('refreshMcp',mcp)
on('seeVersion',()=>selectRelease(receipt))
$('publishFile').onsubmit=guard(async()=>{
 const file=$('skillFile').files[0]
 if(!file||!$('permit').checked||!(/\.zip$/i.test(file.name)||file.name==='SKILL.md')||file.size>4194304)
  throw Error(tr('请选择 SKILL.md 或不超过 4 MiB 的 ZIP。'))
 $('receipt').hidden=true
 const kind=file.name==='SKILL.md'?'markdown':'zip'
 const version=val('release')
 const response=await fetch('/console/publish/'+kind+'/'+version,{method:'POST',headers:consoleHeaders,body:file})
 if(!response.ok)throw Error(({409:tr('版本已存在或发布待核实，请核对云端记录。'),400:tr('请检查文件、版本号和 Skill 格式。')})[response.status]||tr('发布未确认，请先核对云端版本，勿换号重发。'))
 const item=await response.json()
 if(!item.remote||item.version!==version)throw Error(tr('版本回执无效。'))
 $('publishFile').reset()
 await mcp()
 showReceipt(item)
})
for(const id of ['skillFile','release'])$(id).addEventListener('input',()=>{$('permit').checked=false;$('receipt').hidden=true})

const taskBy=id=>tasks.find(t=>t.id===id)
const rev=t=>t.numericOnly?'LF #'+t.remote:'v'+t.version+(t.remote?' · LF #'+t.remote:` ${tr('· 未关联')}`)
const label=t=>t.name+' · '+rev(t)
const comparison=t=>{const skill=directory.find(s=>s.name===t.name);return skill?tr('云端最新 #')+skill.latest:tr('固定执行版本')}
const status=r=>badge(names[r.status]||r.status,r.status==='succeeded'?'':r.status==='failed'?'warn':'neutral')
async function sync(){
 ;[info,tasks,runs,nodes,installed,defaults,overview]=await Promise.all(['/console/info','/tasks','/runs','/runners','/skills','/console/tasks','/console/overview'].map(p=>api(p)))
 text('online',tr('服务在线'))
}

let grouped=false,chosen=[]
const series=()=>overview[period].series
function stats(){
 const {current,previous}=overview[period]
 const metrics=m=>[m.total,m.finished?100*m.success/m.finished:null,m.mean]
 const values=metrics(current),before=metrics(previous)
 const cards=[tr('运行次数'),tr('成功率'),tr('平均耗时')].map((label,i)=>{
  const v=values[i],u=before[i]
  const change=v!=null&&u>0?(v/u-1)*100:null
  const trend=change==null?'':('<em class="'+((change>0)===(i===2)&&change!==0?'negative':'')+`" title="${tr('较上个周期')}">`+(change===0?'':change>0?'↑':'↓')+Math.abs(change).toFixed(1)+'%</em>')
  const val=v==null?'—':(i?v.toFixed(i):v.toLocaleString(locale))+'<i>'+['','%',' s'][i]+'</i>'
  return '<div class="metric"><span class="label">'+label+'</span><div class="row"><strong>'+val+'</strong>'+trend+'</div></div>'
 }).join('')
 $('trend').innerHTML=`<div class="between"><h2>${tr('运行概览')}</h2>`+segment('period',[tr('近 24 小时'),tr('近 7 天')],period)+'</div><div class="metrics">'+cards+`</div><div id="chart" class="plot" role="img" aria-label="${tr('运行次数变化趋势')}"></div>`
 plot()
}
const pinKey='agentpier.quick.v1'
function favorites(){
 let stored
 try{stored=JSON.parse(localStorage.getItem(pinKey))}catch{}
 if(Array.isArray(stored))return stored.map(taskBy).filter(Boolean).slice(0,4)
 const recent=Array.from(new Set([...runs.map(r=>r.task),...tasks.map(t=>t.id)])).map(taskBy).filter(Boolean)
 const important=recent.filter((t,i)=>recent.findIndex(x=>x.name===t.name)===i)
 return [...new Set([...important,...recent])].slice(0,4)
}
function quick(){
 $('quickList').innerHTML=favorites().map(t=>'<div class="row quickitem"><button class="item grow" data-act="task:'+t.id+'">'+identity(t,taskName(t),t.name+' · v'+t.version)+'</button>'+icon('run:'+t.id,`${tr('运行')} `+taskName(t),'play','play')+'</div>').join('')||`<div class="empty">${tr('还没有常用任务')}</div>`
}
function pinsEditor(){
 panel(tr('管理常用任务'),`<p>${tr('最多选择 4 个任务，按选择顺序显示在本浏览器。')}</p><div class="choices" id="pinList"></div>`,`<button class="action" data-act="close">${tr('取消')}</button><button data-act="savepins" class="action primary" id="savePins">${tr('保存')}</button>`,true)
 paintChoices()
}
function paintChoices(){
 $('pinList').innerHTML=tasks.map(t=>'<button class="option '+(chosen.includes(t.id)?'selected':'')+'" data-act="toggle:'+t.id+'" aria-pressed="'+chosen.includes(t.id)+'">'+identity(t,taskName(t),label(t))+(chosen.includes(t.id)?ic('check'):'')+'</button>').join('')||`<div class="empty">${tr('请先新建任务')}</div>`
 text('savePins',tr('保存（')+chosen.length+(locale==='en'?'/4)':'/4）'))
}
function recent(){
 const box=$('recent')
 text('group',grouped?tr('按时间'):tr('按模板'))
 if(!grouped||!runs.length){box.innerHTML=table(runs.slice(0,6));return}
 const list=runs.slice(0,20)
 box.innerHTML=Array.from(new Set(list.map(r=>r.name))).map(name=>{
  const items=list.filter(r=>r.name===name)
  return '<details><summary>'+esc(name)+' · '+counted(items.length,'次')+` <small>${tr('最近实际')} `+esc(rev(items[0]))+' · '+comparison(items[0])+'</small></summary>'+table(items)+'</details>'
 }).join('')
}
function redraw(){
 if(view==='home'){stats();quick();recent()}
 if(view==='tasks')paintTasks()
 if(view==='runs')filter()
}
async function home(){const initial=view;await sync();if(view!==initial)return;show('home');redraw();api('/console/catalog').then(items=>{directory=items}).catch(()=>{directory=[]})}
async function environment(){
 await sync();show('env')
 $('services').replaceChildren()
 entry('services',tr('平台地址'),location.origin,badge(tr('在线')))
 entry('services','Temporal',tr('工作流调度'),badge(info.temporal?tr('已启用'):tr('未启用')))
 for(const name of info.runners){
  const n=nodes.find(x=>x.name===name),live=n&&Date.now()/1000-n.seen<45
  entry('services','Runner · '+name,n?`${tr('最近心跳')} `+stamp(n.seen):tr('等待心跳'),badge(live?tr('在线'):tr('待确认'),live?'':'neutral'))
 }
 entry('services','Langfuse',tr('运行观测与版本托管'),badge(info.cloud?tr('已配置'):tr('未配置'),info.cloud?'':'neutral'))
 entry('services',tr('Skill 版本库'),tr('已校验并缓存'),badge(counted(installed.length,'个版本')))
}
function filter(){
 const q=val('filter').toLowerCase()
 const list=runs.filter(r=>(!templateFilter||templateFilter===r.name)&&(!runFilter||(runFilter===1?r.status==='succeeded':runFilter===2?r.status==='failed':!r.ended))&&
 [r.id,r.task,r.name,r.version,taskName(taskBy(r.task)),names[r.status]].join(' ').toLowerCase().includes(q))
 $('records').innerHTML=table(list)
}
async function records(){
 await sync();show('runs')
 $('runFilters').innerHTML=segment('runFilter',[tr('全部'),tr('成功'),tr('失败'),tr('运行中')],runFilter)+`<select id="runSkill" aria-label="${tr('筛选模板')}"><option value="">${tr('全部模板')}</option></select>`
 for(const n of new Set(installed.map(i=>i.name)))$('runSkill').append(new Option(n,n))
 $('runSkill').value=templateFilter
 $('runSkill').onchange=()=>{templateFilter=val('runSkill');filter()}
 filter()
}
function paintTasks(){
 const list=tasks.filter(t=>(!taskFilter||(taskFilter===1?t.interval&&t.due:t.interval&&!t.due))&&
 (taskName(t)+' '+t.name+' '+t.id).toLowerCase().includes(taskQuery.toLowerCase()))
 $('taskList').innerHTML=table(list,true)
}
async function jobs(){
 await sync();show('tasks')
 $('taskFilters').innerHTML=segment('taskFilter',[tr('全部'),tr('定时任务'),tr('已暂停')],taskFilter)+'<div class="field">'+ic('search')+`<input id="taskQuery" placeholder="${tr('搜索任务或 Skill')}" aria-label="${tr('筛选任务')}"></div>`
 $('taskQuery').value=taskQuery
 $('taskQuery').oninput=()=>{taskQuery=val('taskQuery');paintTasks()}
 paintTasks()
}
function tabs(id,labels,ids,sel=0){
 $(id).replaceChildren(...labels.map((name,k)=>{
  const b=el('button',name,sel===k?'selected':'')
  b.onclick=()=>tabs(id,labels,ids,k)
  $(ids[k]).hidden=k!==sel
  return b
 }))
}
function taskTabs(){
 tabs('taskTabs',[tr('运行参数'),tr('API 调用'),tr('运行历史')],['execute','taskApi','taskHistory'])
 const list=runs.filter(r=>r.task===active.id)
 $('taskHistory').innerHTML=list.map(r=>'<button class="option" data-act="detail:'+r.id+'">'+stateBadge(r)+esc(shortTime(r.created))+' · '+esc(rev(r))+ic('next')+'</button>').join('')||`<div class="empty">${tr('最近 200 条中暂无运行记录')}</div>`
}
function detailTabs(){tabs('detailTabs',[tr('运行结果'),tr('Langfuse 追踪')],['resultBlock','traceBlock'])}

function search(){
 panel(tr('快速查找'),'<div class="field">'+ic('search')+`<input id="find" aria-label="${tr('搜索任务或 Skill')}" placeholder="${tr('搜索任务、Skill 或 Trace ID')}"></div><div id="results" class="results"></div>`,'',true)
 const q=$('find')
 function refresh(){
  const hits=tasks.map(t=>['task:'+t.id,taskName(t),`${tr('任务 ·')} `+label(t)+' · '+t.id.slice(0,8),t])
  for(const i of directory)hits.push(['version:'+i.name+':'+i.latest,i.name,tr('Skill · 最新 #')+i.latest,i])
  if(q.value.trim())for(const r of runs)hits.push(['detail:'+r.id,taskName(taskBy(r.task)),`${tr('运行 ·')} `+r.id,r])
  $('results').innerHTML=hits.filter(h=>(h[1]+h[2]).toLowerCase().includes(q.value.toLowerCase().trim())).slice(0,24).map(h=>picker(...h)).join('')||`<div class="empty">${tr('未找到匹配内容')}</div>`
 }
 q.oninput=refresh;q.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('results').querySelector('button')?.click()}}
 refresh();q.focus()
 api('/console/catalog').then(items=>{if(q.isConnected){directory=items;refresh()}}).catch(()=>{if(q.isConnected)toast(tr('Langfuse 暂不可用，仅搜索任务和运行记录'))})
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-act]')
 if(!b||b.disabled)return
 const [op,a,z]=b.dataset.act.split(':')
 try{
 switch(op){
 case 'menu':document.body.classList.toggle(innerWidth<=1050?'open':'compact');requestAnimationFrame(plot);break
 case 'search':search();break
 case 'help':panel(tr('使用说明'),`<h3>AgentPier</h3><p>${tr('⌘ / Ctrl + K 搜索任务、Skill 或 Trace ID，Esc 关闭面板。')}</p><p>${tr('从 MCP 接入上传获准的 Skill，再新建任务并选择固定版本。常用任务的播放按钮会先打开参数确认。')}</p><p>${tr('概览按创建时间统计。成功率按已结束次数计算，耗时包含排队和重试。历史 HTTP 记录没有区分页面与接口。')}</p>`,'',true);break
 case 'close':dismiss();break
 case 'period':period=Number(a);stats();break
 case 'skillFilter':skillFilter=Number(a);for(const option of b.parentElement.children){option.classList.toggle('chosen',option===b);option.setAttribute('aria-pressed',option===b?'true':'false')}paintSkills();break
 case 'taskFilter':taskFilter=Number(a);await jobs();break
 case 'runFilter':runFilter=Number(a);await records();break
 case 'detail':await details(a);break
 case 'run':case 'task':openTask(taskBy(a));if(op==='run')$('target').focus();break
 case 'edit':configure(taskBy(a),taskBy(a));break
 case 'quality':await evaluation.open('skills',a,Number(z));break
 case 'version':await selectRelease({name:a,remote:Number(z)});break
 case 'choose':await chooseSkill();break
 case 'select':await selectRelease({name:a,remote:Number(z)},true);break

 case 'upload':await mcp();break
 case 'toggle':
  if(chosen.includes(a))chosen=chosen.filter(id=>id!==a)
  else if(chosen.length<4)chosen.push(a)
  else return toast(tr('最多选择 4 个任务'))
  paintChoices();break
 case 'savepins':localStorage.setItem(pinKey,JSON.stringify(chosen));dismiss();quick();break
 }
 }catch(err){notify(err.message,true)}
})
on('pins',()=>{chosen=favorites().map(t=>t.id);pinsEditor()})
on('group',()=>{grouped=!grouped;recent()})
on('start',chooseSkill);on('new',chooseSkill)
on('environment',environment);on('refreshEnv',environment)
$('filter').oninput=filter
for(const [id,fn] of Object.entries({overview:home,browse:catalog,sync:catalog,jobs,all:records,history:records,back:records,refresh:records}))on(id,fn)

drawer.addEventListener('cancel',e=>{e.preventDefault();dismiss()})
drawer.addEventListener('click',e=>{if(e.target===drawer){const r=drawer.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dismiss()}})
window.addEventListener('keydown',e=>{if(e.key==='Escape')document.body.classList.remove('open');if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();if(!drawer.open)search()}})
window.addEventListener('resize',()=>{if(innerWidth>1050)document.body.classList.remove('open');else document.body.classList.remove('compact');plot()})

let directory=[], skillFilter=0,skillQuery='', currentRelease, directoryGeneration=0, selectionGeneration=0
function paintSkills(){
 const cards=directory.map(item=>{
  const {name,latest,production}=item
  const assigned=tasks.filter(t=>t.name===name)
  if(skillFilter && (skillFilter===1)!==Boolean(assigned.length))return ''
  if(!(name+' '+templateName(name)).toLowerCase().includes(skillQuery.toLowerCase()))return ''
  const op='quality:'+name+':'+latest
  const fixed=Array.from(new Set(assigned.filter(t=>t.remote).map(t=>t.remote))).sort((a,b)=>b-a)
  return '<article class="panel skill" data-act="'+op+'"><div class="between"><button class="item grow" data-act="'+op+'">'+identity(item,templateName(name),name)+'</button></div>'+
   `<div class="row badges"><span class="badge neutral">${tr('最新 #')}`+latest+'</span>'+(production?`<span class="badge">${tr('生产 #')}`+production+'</span>':'')+'</div>'+
   '<p>'+(fixed.length?`${tr('任务使用')} `+fixed.map(n=>'#'+n).join(locale==='en'?', ':'、'):tr('暂无已绑定版本'))+'</p>'+
   '<footer class="between"><small>'+counted(assigned.length,'个任务')+`</small><button class="link" data-act="version:`+name+':'+latest+`">${tr('查看版本')} `+ic('right',15)+'</button></footer></article>'
 }).join('')
 $('skillCards').innerHTML=cards||'<div class="panel empty">'+(directory.length?tr('未找到匹配的 Skill'):tr('Langfuse 中还没有 Skill'))+'</div>'
}
async function catalog(){
 const generation=++directoryGeneration
 show('catalog')
 text('catalogStatus',tr('正在读取 Langfuse…'))
 $('skillFilters').replaceChildren();$('skillCards').replaceChildren()
 try{
  const [items]=await Promise.all([api('/console/catalog'),sync()])
  if(generation!==directoryGeneration||view!=='catalog')return
  directory=items
  text('catalogStatus','Langfuse · '+counted(items.length,'个 Skill'))
  $('skillFilters').innerHTML=segment('skillFilter',[tr('全部'),tr('已部署'),tr('未部署')],skillFilter)+'<div class="field">'+ic('search')+`<input id="skillQuery" placeholder="${tr('搜索名称或 Skill')}" aria-label="${tr('筛选 Skill')}"></div>`
  $('skillQuery').value=skillQuery
  $('skillQuery').oninput=()=>{skillQuery=val('skillQuery');paintSkills()}
  paintSkills()
 }catch(err){
  if(generation===directoryGeneration&&view==='catalog'){
   text('catalogStatus',tr('无法读取 Langfuse 目录，请检查运行环境。已部署任务可继续运行。'))
   $('skillCards').append(btn(tr('重新加载'),catalog))
  }
 }
}
async function chooseSkill(){
 panel(tr('新建任务'),`<p>${tr('正在读取 Langfuse…')}</p>`)
 const generation=watch
 try{
  const [items]=await Promise.all([api('/console/catalog'),sync()])
  if(generation!==watch)return
  directory=items
  panel(tr('新建任务'),`<h2>${tr('选择 Skill')}</h2><div class="choices">`+(items.map(item=>
    picker('select:'+item.name+':'+item.latest,templateName(item.name),item.name+` ${tr('· 最新 #')}`+item.latest,item)
  ).join('')||`<p>${tr('还没有可用的 Skill。')}</p>`)+'</div>',`<button class="action" data-act="upload">${tr('从 Codex 上传')}</button>`)
 }catch(err){
  if(generation===watch)panel(tr('新建任务'),`<p>${tr('无法读取 Langfuse 目录，请检查运行环境。')}</p>`,`<button class="action" data-act="choose">${tr('重试')}</button>`)
 }
}
function selectRelease(item,creating=false){
 const {name,remote}=item
 if(!remote)throw Error(tr('此记录没有 Langfuse 版本编号。'))
 show('skillSheet')
 text('dt',creating?tr('新建任务'):tr('Skill 详情'))
 $('skillIdentity').innerHTML=identity(item,templateName(name),name)
 $('releaseList').replaceChildren()
 $('releaseInfo').hidden=true
 $('contents').hidden=true
 currentRelease=null
 $('df').replaceChildren()
 if(creating)$('df').append(btn(tr('上一步'),chooseSkill))
 $('df').append($('deploy'))
 $('deploy').disabled=true
 const generation=watch
 const first=directory.find(x=>x.name===name)?.latest
 const start=first&&first>=remote&&first-remote<10?first:remote
 async function load(before){
  const loading=el('p',tr('正在读取 Langfuse 版本…'))
  $('releaseList').append(loading)
  try{
   const data=await api('/console/catalog/'+name+'/'+before)
   if(generation!==watch)return
   loading.remove()
   for(const version of data.versions){
    const row=btn('',()=>pick(version,row))
    row.className='option release'
    row.dataset.remote=version.remote
    const used=tasks.filter(t=>t.name===name&&t.remote===version.remote)
    row.innerHTML='<span class="radio"></span><span class="grow"><b>'+esc(rev(version))+'</b><small>'+counted(used.length,'个固定任务')+`</small></span>`+
     (version.latest?`<span class="badge neutral">${tr('最新')}</span>`:'')+(version.production?`<span class="badge">${tr('生产')}</span>`:'')
    $('releaseList').append(row)
    if(version.remote===remote&&!currentRelease)pick(version,row)
   }
   if(before===start&&!currentRelease)$('releaseList').prepend(el('p',tr('所选版本已不可用，请重新选择。')))
   if(data.before){
    const more=btn(tr('更早版本'),()=>{more.remove();return load(data.before)})
    $('releaseList').append(more)
   }
  }catch(err){
   if(generation!==watch)return
   loading.remove()
   const retry=btn(tr('读取失败，点击重试'),()=>{retry.remove();return load(before)})
   $('releaseList').append(retry)
  }
 }
 return load(start)
}
function pick(item,row){
 currentRelease=item;selectionGeneration++
 for(const button of $('releaseList').querySelectorAll('.release')){
  button.classList.toggle('selected',button===row)
  button.setAttribute('aria-pressed',button===row?'true':'false')
 }
 $('releaseInfo').hidden=false
 $('contents').hidden=true
 text('selection',rev(item))
 text('deploy',tr('部署此版本'))
 $('deploy').disabled=!!$('deploy').busy
 const list=tasks.filter(t=>t.name===item.name&&t.remote===item.remote)
 $('selection').append(' ',btn(tr('质量评测'),()=>evaluation.open('skills',item.name,item.remote)))
 $('linked').replaceChildren(...list.map(t=>btn(taskName(t),()=>openTask(t))))
 $('bound').hidden=!list.length
 text('boundCount',tr('关联任务（')+list.length+(locale==='en'?')':'）'))
 $('bound').open=false
}
async function verified(){
 const item=currentRelease,gen=watch,seq=selectionGeneration
 const check=()=>{if(gen!==watch||seq!==selectionGeneration||!item)throw Error(tr('版本选择已变化，请重试。'))}
 check()
 const bound=await api('/console/langfuse',{name:item.name,version:item.version,remote:item.remote})
 check()
 if(bound.name!==item.name||bound.remote!==item.remote||bound.version!==item.version)throw Error(tr('云端返回版本不一致。'))
 const pkg=await api('/console/package/'+item.name+'/'+item.version)
 const bytes=Uint8Array.from(atob(pkg.archive),x=>x.charCodeAt(0))
 const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))
 check()
 if(pkg.version!==item.version||pkg.name!==item.name||pkg.sha256!==bound.sha256||
    Array.from(hash,x=>x.toString(16).padStart(2,'0')).join('')!==bound.sha256)throw Error(tr('文件校验失败，已停止。'))
 return {...pkg,bytes,remote:item.remote,numericOnly:item.numericOnly}
}
on('preview',async()=>{
 const pkg=await verified()
 text('files',pkg.files.join('\n'));text('markdown',pkg.markdown);text('digest',pkg.sha256)
 $('contents').hidden=false;$('contents').scrollIntoView({block:'nearest'})
})
on('download',async()=>{
 const pkg=await verified()
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([pkg.bytes],{type:'application/zip'}))
 link.download=pkg.name+'-'+pkg.version+'.zip'
 link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000)
})
on('deploy',async()=>{
 text('deploy',tr('正在校验…'))
 try{configure(await verified())}finally{text('deploy',tr('部署此版本'))}
})
on('library',catalog)
on('copySample',()=>copy($('sample').textContent))
function defaultInput(field,id){
 const v=defaults[id]?.input
 $(field).value=typeof v==='string'?v:JSON.stringify(v, null,2)??''
 $(field).readOnly=v!==undefined&&typeof v!=='string'
 $(field).title=$(field).readOnly?tr('结构化参数保留原值'):''
}
function payload(id,field,url){
 const data={}
 if(val(url))data.url=val(url)
 if(!$(field).readOnly&&($(field).value||defaults[id]?.input!==undefined))data.input=$(field).value
 return data
}
let approved=[]
function fillSample(){
 const x=approved.find(d=>d.id===val('piDataset'))?.items[Number(val('piSample'))]?.input
 if(x){$('url').value=x.url;$('input').value=x.input}
}
function loadSamples(){
 const rows=approved.find(d=>d.id===val('piDataset'))?.items||[]
 $('piSample').replaceChildren(...rows.map((r,i)=>new Option(r.input.input+' · '+r.input.url,i)))
 fillSample()
}
$('piDataset').onchange=loadSamples
$('piSample').onchange=fillSample
$('piEnabled').onchange=()=>{
 const use=$('piEnabled').checked
 $('piDetails').hidden=!use
 $('attempts').disabled=use
 $('runner').disabled=use
 if(use){$('runner').value='local';$('attempts').value=1;loadSamples()}
}
function configure(pkg,t){
 if(piBlocked(t))return openTask(t)
 $('piSetup').hidden=true;$('piEnabled').checked=false;$('piDetails').hidden=true;$('attempts').disabled=!!t?.pi
 if(!t&&pkg.remote)api('/console/evaluation').then(r=>{
   if(editing||pin.sha256!==pkg.sha256)return
   approved=r.datasets.filter(d=>d.items.every(x=>typeof x.input?.url==='string'&&typeof x.input.input==='string'))
   $('piDataset').replaceChildren(...approved.map(d=>new Option(d.name+' · '+counted(d.items.length,'条 ·')+` `+d.id.slice(0,8),d.id)))
   $('piSetup').hidden=!approved.length
 }).catch(()=>{})
 pin={name:pkg.name,version:pkg.version,sha256:pkg.sha256,remote:pkg.remote??null};editing=t?.id
 show('settings');$('taskTitle').value=t?(t.title||taskName(t)):templateName(pkg.name);text('settingTitle',t?tr('修改任务配置'):tr('配置新任务'));text('pin',`${tr('固定')} `+label(pkg))
 text('save',t?tr('保存修改'):tr('创建任务'))
 $('runner').disabled=!!t;options('runner',info.runners);$('runner').value=t?.runner||info.runners[0]
 $('attempts').value=t?.max_attempts||3;$('interval').value=t?.interval||0
 $('url').value=defaults[editing]?.url||'';defaultInput('input',editing);$('url').required=!!defaults[editing]?.url||!t||Number(val('interval'))>0
}
$('config').onsubmit=guard(async()=>{
 const cfg={title:val('taskTitle'),runner:val('runner'),interval:Number(val('interval')),max_attempts:Number(val('attempts')),defaults:payload(editing,'input','url')}
 if(!editing&&$('piEnabled').checked){
   cfg.pi={confirm:true,dataset:val('piDataset'),limit:Number(val('piBudget'))}
   cfg.defaults=approved.find(d=>d.id===cfg.pi.dataset).items[Number(val('piSample'))].input
   if(cfg.defaults.url!==$('url').value||cfg.defaults.input!==$('input').value)throw Error(tr('默认输入必须与授权样本一致'))
   if(!confirm(`${tr('确认允许百炼处理该数据集的输入和当前 Skill 指令？总额度')} `+cfg.pi.limit+(locale==='en'?'.':' 次。')))return
 }
 let id=editing
 if(id)await api('/tasks/'+id+'/settings',cfg)
 else{const task=await api('/tasks',{...pin,...cfg});id=task.id;keys.set(id,task.token)}
 panel(editing?tr('配置已更新'):tr('任务已创建'),`<p>${tr('正在刷新任务列表…')}</p>`)
 const generation=watch
 try{await sync();redraw()}catch{
  if(generation===watch){text('dc',tr('保存成功，列表刷新失败，请勿重复提交。'));if(keys.has(id))$('df').append(btn(tr('复制调用凭据'),()=>copy(keys.get(id))));$('df').append(btn(tr('刷新任务列表'),jobs))}
  return
 }
 if(generation!==watch)return
 openTask(taskBy(id));notify(editing?tr('配置已更新。'):tr('任务已创建，请及时复制调用凭据。'))
})
function policy(t){return (t.pi?(t.pi.model?'Pi · '+t.pi.model+` ${tr('· 剩余')} `+counted(t.pi.remaining,'次 ·')+` `:t.pi.remaining?`${tr('Pi 授权已失效，请重新部署 ·')} `:`${tr('Pi · 额度已用完 ·')} `):'')+t.runner+` ${tr('· 最多')} `+t.max_attempts+(locale==='en'?(t.max_attempts===1?' attempt · ':' attempts · '):' 次 · ')+(!t.interval?tr('仅手动和 API'):(`${tr('每')} `+t.interval+` ${tr('秒 ·')} `+(t.due?`${tr('下次')} `+stamp(t.due):tr('已暂停'))))}
const piBlocked=t=>!!t?.pi&&(!t.pi.remaining||!t.pi.model)
on('redeploy',()=>selectRelease(active,true))
function openTask(t){
 const blocked=piBlocked(t)
 $('call').disabled=blocked
 $('redeploy').hidden=!blocked
 $('edit').disabled=blocked
 $('pause').disabled=blocked&&!t.due
 text('call',blocked?tr('请重新部署后再运行'):tr('立即运行'))
 $('piRun').checked=false;$('piConsent').hidden=true
 active=t;show('task');api('/console/evaluation').then(r=>{if(active===t)$('piConsent').hidden=!!t.pi||!r.pi||t.runner!=='local'||t.mode==='url'}).catch(()=>{});taskTabs();text('taskName',taskName(t)+' · '+rev(t));text('policy',policy(t))
 text('endpoint',location.origin+'/tasks/'+t.id+'/run')
 $('copyKey').hidden=!keys.has(t.id);$('pause').hidden=!t.interval;text('pause',t.due?tr('暂停定时'):tr('恢复定时'))
 $('target').value=defaults[t.id]?.url||'';defaultInput('question',t.id)
 text('tokenNote',keys.has(t.id)?tr('调用凭据仅本次创建后可复制，刷新后无法取回。'):tr('请使用创建任务时保存的凭据。'))
 text('example',`Authorization: Bearer <${tr('任务凭据')}>\nContent-Type: application/json\n\n`+JSON.stringify({url:val('target')||'https://example.org',input:defaults[t.id]?.input??''},null,2))
}
on('pause',async()=>{const t=active;await api('/tasks/'+t.id+(t.due?'/pause':'/resume'),{});await sync();redraw();openTask(taskBy(t.id))})
on('edit',()=>configure(active,active));on('cancel',dismiss)
$('execute').onsubmit=guard(async()=>{if(piBlocked(active))return;const result=await api('/console/run/'+active.id,{...payload(active.id,'question','target'),...($('piRun').checked?{agentpier_pi:'qwen4-35b-a3b'}:{})},crypto.randomUUID());await details(result.id)})
async function copy(v){await navigator.clipboard.writeText(v);notify(tr('已复制到剪贴板。'))}
on('copy',()=>copy($('endpoint').textContent));on('copyKey',()=>copy(keys.get(active.id)))
on('copyTrace',()=>copy(rid))
async function details(id){
 show('detail');detailTabs();$('toTask').onclick=null;rid=id;text('rid',id);$('again').hidden=true
 for(const key of ['attemptLog','resultTitle','runMeta','cloud','outcome','request','answer','spans'])text(key,'')
 $('lf').hidden=!info.cloud;if(info.cloud)$('lf').href=info.cloud
 await observe(++watch)
}
async function observe(gen,count=0){
 clearTimeout(timer)
 try{
 const r=await api('/runs/'+rid)
 if(gen!==watch)return
 $('toTask').onclick=()=>openTask(taskBy(r.task))
 $('answer').classList.toggle('error',r.status==='failed')
 text('resultTitle',taskName(taskBy(r.task))+' · '+r.name);text('runMeta',`${tr('实际')} `+rev(r)+' · '+comparison(r)+' · '+stamp(r.created)+' · '+r.runner+' · '+r.source+' · '+r.sha256.slice(0,12))
 $('outcome').replaceChildren(status(r));text('request',JSON.stringify(r.input,null,2))
 text('answer',r.result?.text|| (r.result?JSON.stringify(r.result,null,2):r.status==='failed'?tr('执行失败，请检查尝试记录。'):tr('等待执行结果…')))
 $('attemptLog').replaceChildren()
 for(const a of r.attempts)entry('attemptLog',attemptLabel(a.attempt),stamp(a.started)+' · '+(a.ended?Math.round(1000*(a.ended-a.started))+' ms':tr('执行中'))+(a.error?' · '+a.error:''),status(a))
 const done=['failed','succeeded'].includes(r.status)
 const known=runs.find(x=>x.id===r.id)
 if(!known||known.status!==r.status){await sync();redraw();if(gen!==watch)return}
 const cannotRetry=r.input?.agentpier_pi||piBlocked(taskBy(r.task))
 $('again').hidden=r.status!=='failed'||!!cannotRetry
 if(r.status==='failed'&&cannotRetry)text('answer',r.input?.agentpier_pi?tr('执行失败。单次授权不可重试，请打开任务重新确认。'):tr('执行失败。Pi 额度已用完或授权失效，请打开任务重新部署。'))
 let pending=!done||r.observation==='pending'
 text('cloud',names[r.observation]||r.observation)
 if(r.observation==='sent'){
 const data=await api('/traces/'+rid)
 if(gen!==watch)return
 text('cloud',({verified:tr('云端已核验'),waiting:tr('已发送，等待云端'),off:tr('未配置'),error:tr('回读失败')})[data.state])
 $('spans').replaceChildren()
 for(const x of data.spans.sort((a,b)=>a.name==='agentpier.execute'?-1:b.name==='agentpier.execute'?1:0))
 entry('spans',x.name,x.id+' · '+x.level+' · '+(x.endTime?(Date.parse(x.endTime)-Date.parse(x.startTime))+' ms':tr('记录中')))
 pending=data.state==='waiting'
 }
 if(pending&&count<35)timer=setTimeout(()=>observe(gen,count+1),Math.min(800+count*400,4500))
 }catch(e){if(gen===watch)notify(e.message+` ${tr('可重新核验原记录。')}`,true)}
}
on('readback',()=>observe(++watch));on('again',async()=>details((await api('/runs/'+rid+'/retry',{},crypto.randomUUID())).id))
async function startDemo(){
 $('offline').hidden=true
 try{await home()}catch(e){
  text('reason',e instanceof TypeError?tr('无法连接平台服务，恢复后请重试。'):e.message)
  text('online',tr('连接失败'));$('offline').hidden=false
 }
}
on('retryDemo',startDemo)
startDemo()
