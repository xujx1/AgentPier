'use strict'
const $ = id => document.getElementById(id)
const meta = document.querySelector('meta[name=session]')
if (meta.content) sessionStorage.setItem('operator',meta.content)
meta.remove()
history.replaceState(null,'','/')
const session = sessionStorage.getItem('operator')
const tokens = new Map()
let info, packages=[], tasks=[], selected='', watching=false, currentTask
const states={}
function labelStates(){Object.assign(states,{succeeded:tr('成功'),failed:tr('失败'),queued:tr('等待执行'),running:tr('执行中'),dispatch:tr('等待派发'),expired:tr('租约过期')})}
labelStates()
const value=id=>$(id).value.trim()
const label=(node,text)=>{node.textContent=text;return node}
const tag=(name,text)=>label(document.createElement(name),text)
function fail(err) {
  if($('dialog').open) label($('importHint'),err.message)
  else {label($('message'),err.message);$('message').hidden=false}
}
function action(id,fn) {
  $(id).onclick=async()=>{
    $('message').hidden=true
    $(id).disabled=true
    try {await fn()}catch(e){fail(e)}finally{$(id).disabled=false}
  }
}
async function api(path,body,auth=session,requestId) {
  const headers={Authorization:'Bearer '+auth}
  if(requestId) headers['Idempotency-Key']=requestId
  if(body!==undefined && !(body instanceof File)){
    headers['Content-Type']='application/json'
    body=JSON.stringify(body)
  }
  const response=await fetch(path,{method:body===undefined?'GET':'POST',headers,body,cache:'no-store'})
  if(!response.ok){
    if(response.status===401){
      $('locked').hidden=false
      $('app').hidden=true
      label($('health'),tr('未解锁'))
    }
    throw new Error(({400:tr('请检查网址、版本、包格式、来源权限或摘要。'),401:tr('请重新从本机入口打开。'),403:tr('当前身份无权执行此操作。'),409:tr('发现版本或请求冲突，请核对已有内容。'),503:tr('依赖服务暂不可用，请检查连接。')})[response.status]||tr('请求未完成，请检查服务。'))
  }
  return response.json()
}
const versionId=p=>p.name+'@'+p.version
const pkgId=p=>versionId(p)+'#'+p.sha256
function destination(item,runner) {
  if(!item)return ''
  if(runner!=='local')return tr('指令、目标地址和业务输入交给独立节点。请核实该节点的模型配置。')
  if(item.mode==='parse')return tr('此版本只解析目标地址，不访问网页。')
  const model={off:tr('模型未启用，模型任务将失败。'),local:tr('本地模型处理指令、目标地址和业务输入。'),external:tr('指令、目标地址和业务输入将发送给外部模型。')}[info.model]
  return item.mode==='model'?model:tr('执行方式待导入校验。若为模型任务，')+model
}
function showPackage() {
  const item=packages.find(p=>pkgId(p)===value('package'))
  $('deploy').disabled=!item
  label($('digest'),item?'SHA-256  '+item.sha256:tr('还没有可用版本'))
  label($('modeHint'),item?.conflict?tr('已导入的同版本摘要不同。请选择已导入版本或发布新版本。'):destination(item,value('runner')))
  if(item?.conflict)$('deploy').disabled=true
}
async function loadPackages(id) {
  const [hosted,installed,updated]=await Promise.all([api('/registry'),api('/skills'),api('/console/info')])
  packages=hosted.map(p=>{
    const local=installed.find(x=>versionId(x)===versionId(p))
    const conflict=local&&local.sha256!==p.sha256
    return {...p,hosted:true,conflict,mode:updated.modes[p.sha256]||(!conflict&&local?.mode)}
  })
  for(const item of installed) if(!packages.some(p=>pkgId(p)===pkgId(item))) packages.push(item)
  $('package').replaceChildren(...packages.map(p=>new Option(p.name+' · '+p.version+(p.conflict?` ${tr('· 摘要冲突')}`:p.hosted?'':` ${tr('· 已导入')}`),pkgId(p))))
  if(id)$('package').value=id
  showPackage()
}
function showTask() {
  currentTask=tasks.find(t=>t.id===value('task'))
  label($('taskHint'),destination(currentTask,currentTask?.runner))
  $('call').disabled=$('copy').disabled=!currentTask
  $('export').hidden=!tokens.has(currentTask?.id)
  $('pause').hidden=!currentTask?.due
  label($('path'),currentTask?location.origin+'/tasks/'+currentTask.id+'/run':tr('创建任务后显示调用地址'))
}
async function loadTasks(id) {
  tasks=(await api('/tasks')).reverse()
  const options=tasks.map(t=>new Option(t.name+' · '+t.version+' · '+t.runner+' / '+t.id.slice(0,7)+(t.due?` ${tr('· 定时')}`:''),t.id))
  $('task').replaceChildren(...(options.length?options:[new Option(tr('暂无任务，请先部署'),'')]))
  if(id)$('task').value=id
  showTask()
}
$('runner').onchange=$('package').onchange=showPackage
$('task').onchange=showTask
$('interval').onchange=()=>{$('schedule').hidden=value('interval')==='0'}
action('deploy',async()=>{
  const item=packages.find(p=>pkgId(p)===value('package'))
  if(!item||item.conflict)throw new Error(tr('请选择可用版本。'))
  const {name,version,sha256}=item
  const pkg={name,version,sha256}
  if(item.hosted)await api('/import',{...pkg,source:'registry'})
  const interval=Number(value('interval'))
  const defaults=interval?{url:value('scheduledUrl'),input:value('scheduledInput')}:{}
  const t=await api('/tasks',{...pkg,runner:value('runner'),interval,defaults,max_attempts:Number(value('attempts'))})
  tokens.set(t.id,t.token)
  await loadTasks(t.id)
  if(name==='short-answer'&&!value('input'))$('input').value='What is the capital of France?'
  $('target').focus()
})
action('copy',async()=>{
  await navigator.clipboard.writeText($('path').textContent)
  label($('copy'),tr('已复制'))
  setTimeout(()=>label($('copy'),tr('复制地址')),1500)
})
action('credential',async()=>{
  await navigator.clipboard.writeText(tokens.get(currentTask.id))
  label($('credential'),tr('已复制'))
  setTimeout(()=>label($('credential'),tr('复制调用凭据')),1500)
})
action('pause',async()=>{
  const id=currentTask.id
  await api('/tasks/'+id+'/pause',{})
  await loadTasks(id)
})
action('call',async()=>{
  const token=tokens.get(currentTask.id)
  const path=token?'/tasks/'+currentTask.id+'/run':'/console/run/'+currentTask.id
  const job=await api(path,{url:value('target'),input:value('input')},token||session,crypto.randomUUID())
  selected=job.id
  await refresh()
  $('state').scrollIntoView({block:'nearest',behavior:'smooth'})
})
action('retry',async()=>{
  const job=await api('/runs/'+selected+'/retry',{},session,crypto.randomUUID())
  selected=job.id
  await refresh()
})
$('add').onclick=()=>$('dialog').showModal()
$('close').onclick=()=>$('dialog').close()
$('source').onchange=()=>{
  const kind=value('source')
  $('upload').hidden=kind!=='upload'
  $('remote').hidden=kind==='upload'
  $('github').hidden=kind!=='github'
}
$('location').oninput=()=>{$('format').value=value('location')?'markdown':'zip'}
action('save',async()=>{
  const source=value('source'), version=value('version')
  let pkg
  if(source==='upload'){
    const file=$('file').files[0]
    if(!file||file.size>4194304)throw new Error(tr('请选择不超过 4 MiB 的 ZIP 文件。'))
    pkg=await api('/registry/'+encodeURIComponent(version),file)
  }else{
    pkg=await api('/import',{source,version,name:value('name'),url:value('originUrl'),
      commit:value('commit'),path:value('location'),format:value('format'),sha256:value('sha')})
  }
  await loadPackages(pkgId(pkg))
  $('dialog').close()
})
async function detail(id) {
  const r=await api('/runs/'+id)
  if(selected!==id)return
  label($('state'),(states[r.status]||r.status)+' · '+r.name+'@'+r.version+' / '+r.runner)
  label($('result'),r.result?JSON.stringify(r.result,null,2):r.status==='failed'?tr('执行失败，请检查下方尝试记录。'):tr('等待执行结果…'))
  label($('rid'),'Run  '+r.id)
  $('retry').hidden=r.status!=='failed'
  label($('attemptLog'),r.attempts.map(a=>attemptLabel(a.attempt)+' '+(states[a.status]||a.status)+(a.ended?' · '+Math.round(1000*(a.ended-a.started))+' ms':'')+(a.error?' · '+a.error:'')).join('　'))
  let text=({off:tr('追踪已关闭'),sent:tr('追踪已发送'),pending:tr('等待追踪'),error:tr('追踪投递失败'),incomplete:tr('追踪配置不完整')})[r.observation]
  if(info.observation==='local'&&r.observation==='sent'){
    try {
      const trace=await api('/traces/'+id)
      text=`${tr('本地追踪已回读 ·')} `+trace.resourceSpans[0].scopeSpans[0].spans.length+` ${tr('条记录')}`
    }catch{text=tr('此运行无本地追踪')}
  }
  if(selected===id)label($('trace'),text)
}
async function refresh(){
  if(watching)return
  watching=true
  try{
    const rows=await api('/runs')
    label($('count'),`${tr('最近')} `+rows.length+` ${tr('条')}`)
    if(!selected)selected=rows[0]?.id||''
    const list=rows.map(r=>{
      const el=document.createElement('button')
      const name=tasks.find(t=>t.id===r.task)?.name||r.task.slice(0,7)
      el.append(tag('b',name),tag('span',new Date(r.created*1000).toLocaleTimeString(locale)),tag('span',states[r.status]||r.status))
      el.title=r.id
      el.lastChild.className=r.status==='failed'?'bad':r.status==='succeeded'?'ok':''
      if(selected===r.id)el.className='selected'
      el.onclick=()=>{selected=r.id;refresh().catch(fail)}
      return el
    })
    $('rows').replaceChildren(...(list.length?list:[tag('p',tr('还没有运行记录。调用任务后可在此查看结果。'))]))
    if(selected)await detail(selected)
  }finally{watching=false}
}
action('refresh',refresh)
bindLanguage(async () => {
  labelStates()
  if (!session || !info) {label($('health'),tr('未解锁'));return}
  labelService()
  try {
    await Promise.all([loadPackages(value('package')),loadTasks(value('task'))])
    await refresh()
  } catch(err) {fail(err)}
})
async function init(){
  if(!session){$('locked').hidden=false;label($('health'),tr('未解锁'));return}
  info=await api('/console/info')
  $('app').hidden=false
  labelService()
  $('runner').replaceChildren(...info.runners.map(n=>new Option(n,n)))
  $('runner').value='local'
  await Promise.all([loadPackages(),loadTasks()])
  await refresh()
  setInterval(()=>{if(!document.hidden)refresh().catch(fail)},1800)
}
init().catch(error=>{label($('health'),tr('连接异常'));fail(error)})

function labelService(){
  label($('health'),tr('本机已连接'))
  $('meta').replaceChildren(...[info.temporal?'Temporal':tr('SQLite 调度'),
    {local:tr('本地模型'),external:tr('外部模型'),off:tr('内置解析')}[info.model],
    {local:tr('本地追踪'),external:tr('外部追踪'),off:tr('追踪关闭')}[info.observation]].map(x=>tag('span',x)))
}
