// Exercise the shipped assets with isolated JSON fixtures. No live requests.
const {chromium} = require(process.env.PIER_PLAYWRIGHT || 'playwright-core')
const assert = require('node:assert/strict')
const path = require('node:path')
async function run() {
  const browser = await chromium.launch({channel:'chrome'})
  try {
    const page = await browser.newPage({viewport:{width:375,height:812},locale:'zh-CN'})
    page.setDefaultTimeout(4000)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    const task={name:'fixture',sha256:'a'.repeat(64),version:'1.0.0',remote:1,runner:'local',id:'one',max_attempts:1,pi:{remaining:0,model:'fixture'}}
    // A task title that matches a UI translation must still be treated as data.
    task.title='运行记录'
    const sample={input:'Example',expectedOutput:'Example'}
    const dataset={id:'snapshot',name:'Test',items:[sample],cloud:{}}
    const batch={id:'old',targets:[task,{...task,remote:2}],dataset:dataset.id,budget:2,progress:2,reserved:2,status:'completed',model:'fixture',rule:'word',report:{rows:[],eligible:true}}
    const ev={busy:true,reviewer:false,datasets:[dataset],scores:[],skipped:[],bindings:[],batches:[
      {...batch,id:'running',status:'running'}, {...batch,id:'ready',status:null,progress:0,reserved:0},batch]}
    const metric={total:0,finished:0}
    const failed={...task,id:'run',task:'one',source:'http',created:1,status:'failed',attempts:[],input:{}}
    const fixtures={'/console/info':{runners:['local']},'/tasks':[task],'/runs':[failed],'/runs/run':failed,'/skills':[task],'/runners':[],
      '/console/tasks':{},'/console/overview':[{series:[0,0],current:metric,previous:metric}],
      '/console/evaluation':ev,'/console/catalog':[{name:'fixture',latest:2}],'/console/catalog/fixture/2':{versions:[task]}}
    let polls=0
    await page.route('**/*',async route=>{
      const url=new URL(route.request().url())
      if(route.request().method()!=='GET'||url.host!=='fixture.invalid'){errors.push('unexpected request');return route.abort()}
      const p=url.pathname
      if(p==='/console/evaluation')polls++
      if(p in fixtures)return route.fulfill({json:fixtures[p]})
      if(['/','/manage.i18n.js','/manage.js','/manage.css','/manage.eval.js'].includes(p))
        return route.fulfill({path:path.resolve('agentpier',p==='/'?'manage.html':p.slice(1))})
      return route.abort()
    })
    await page.goto('http://fixture.invalid/')
    const q=s=>page.locator(s).first()
    const nav=async id=>{await q('button[data-act="menu"]').click();await q('#'+id).click()}
    const close=()=>page.keyboard.press('Escape')
    await q('#chart svg').waitFor()
    assert.equal(await q('html').getAttribute('lang'),'en')
    assert.equal(await q('#overview').innerText(),'Dashboard')
    assert.match(await q('#quickList').innerText(),/运行记录/)
    assert.equal(await q('#filter').getAttribute('placeholder'),'Search by Skill, status, or run ID')
    await q('#language').click()
    assert.equal(await q('html').getAttribute('lang'),'zh-CN')
    assert.equal(await q('#overview').innerText(),'工作台')
    await q('#quickList [data-act="task:one"]').click()
    assert.ok(await q('#call').isDisabled(),'spent Pi task')
    assert.ok(await q('#redeploy').isVisible())
    await close()
    await q('#recent [data-act="detail:run"]').click()
    await q('#answer').getByText(/执行失败/).waitFor()
    assert.ok(await q('#again').isHidden())
    await close()
    delete task.pi
    failed.input={agentpier_pi:'qwen4-35b-a3b'}
    await page.reload()
    await q('#chart svg').waitFor()
    assert.equal(await q('html').getAttribute('lang'),'zh-CN')
    await q('#recent [data-act="detail:run"]').click()
    await q('#answer').getByText(/单次授权不可重试/).waitFor()
    assert.ok(await q('#again').isHidden())
    await close()
    failed.input={}
    await q('#recent [data-act="detail:run"]').click()
    await q('#again').waitFor({state:'visible'})
    await close()
    await nav('browse')
    await q('#skillCards button[data-act^="quality:"]').click()
    await page.getByText(/所选版本已不可用/).waitFor()
    await nav('evRuns')
    await q('[data-ev="pair:0"]').waitFor()
    assert.match(await q('#evaluation').innerText(),/运行完成/)
    await q('[data-ev="pair:0"]').click()
    const reads=polls
    await page.waitForTimeout(4600)
    assert.ok(polls>reads && await q('#drawer').isVisible(),'polling should preserve evidence drawer')
    await close()
    await q('#实验记录').selectOption('1')
    assert.ok(await q('[data-ev="confirm"]').isDisabled())
    await q('#language').click()
    assert.equal(await q('#实验记录').getAttribute('aria-label'),'Experiment history')
    assert.equal(await q('#实验记录').inputValue(),'1')
    assert.ok(await q('[data-ev="confirm"]').isDisabled())
    await q('#language').click()
    ev.busy=false
    ev.reviewer=true
    await nav('evRuns')
    await page.getByText(/复核身份/).first().waitFor()
    assert.ok(await q('[data-ev="confirm"]').isDisabled())
    await q('#language').click()
    await page.reload()
    await q('#chart svg').waitFor()
    assert.equal(await q('html').getAttribute('lang'),'en')
    await nav('connect')
    await q('#release').fill('1.2.3')
    await q('#language').click()
    assert.equal(await q('#release').inputValue(),'1.2.3')
    assert.equal(await q('#submitFile').innerText(),'上传并核验')
    assert.deepEqual(errors,[])
    console.log('PASS mobile: language preference, data and forms, exhausted grant, retry policy, deleted version, polling, reviewer controls')
  } finally {await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
