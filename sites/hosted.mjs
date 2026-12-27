// Bundle with registry.mjs for the private Sites Worker.
import registry from './registry.mjs'

const escape = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))

export default {
  async fetch(request,env) {
    const url=new URL(request.url)
    if(url.pathname!=='/' || request.method!=='GET')return registry.fetch(request,env)
    if(!request.headers.get('oai-authenticated-user-id'))return new Response('Sign in required',{status:401})
    const catalog=await registry.fetch(new Request(new URL('/skills',url),{headers:{Authorization:'Bearer '+env.READ_KEY}}),env)
    if(!catalog.ok)return new Response('Registry unavailable',{status:503})
    const entries=await catalog.json()
    const rows=entries.map(item=>`<li><div><strong>${escape(item.name)}</strong><span>v${escape(item.version)}</span></div><small>SHA-256</small><code>${escape(item.sha256)}</code></li>`).join('')
    return new Response(`<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentPier · Skill 版本库</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f6f9;color:#122f40;font:16px/1.6 system-ui,sans-serif}
header{background:#102c3e;color:white}main,nav{width:min(880px,92%);margin:auto}nav,li div,.title{display:flex;align-items:center;justify-content:space-between;gap:16px}
nav{height:72px}b{font-size:22px}nav span{color:#86ead3}main{padding:48px 0}
h1{font-size:clamp(24px,4vw,34px);margin:0}p,small,.title span{color:#456079}
p{margin:8px 0 32px}ul{padding:0}li{list-style:none;background:#fff;padding:24px;border:1px solid #cddce5;border-radius:12px;margin-bottom:16px}li span{background:#ddf7ef;color:#066858;padding:4px 12px;border-radius:8px}
strong{font-size:20px;overflow-wrap:anywhere}small{font-size:14px;display:block;margin:18px 0 3px}code{overflow-wrap:anywhere;font-size:14px;user-select:all}
</style>
<header><nav><b>AgentPier</b><span>私有托管</span></nav></header>
<main><div class="title"><h1>Skill 版本库</h1><span>${entries.length} 个版本</span></div>
<p>在 Codex 开发并发布版本。在 AgentPier 部署时，核对名称、版本号和文件摘要。</p>
<ul>${rows||'<li>还没有发布版本。</li>'}</ul></main></html>`,{headers:{'Content-Type':'text/html; charset=UTF-8','Cache-Control':'private, no-store','Content-Security-Policy':"default-src 'none';style-src 'unsafe-inline';frame-ancestors 'none'"}})
  }
}
