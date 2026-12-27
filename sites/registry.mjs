// Registry only. Keep the site private and bind a dedicated R2 bucket.
const limit = 4 * 1024 * 1024
const path = /^\/skills\/([a-z0-9][a-z0-9-]{0,63})\/(\d{1,6}\.\d{1,6}\.\d{1,6})$/
const reply = (status, body = null, headers = {}) =>
  new Response(body ?? '{}', {status, headers: {'Content-Type':'application/json','Cache-Control':'private, no-store', ...headers}})

export default {
  async fetch(request, env) {
    const auth = request.headers.get('Authorization')
    const write = request.method === 'PUT'
    const key = write ? env.WRITE_KEY : env.READ_KEY
    if (!key || auth !== 'Bearer '+key || env.WRITE_KEY === env.READ_KEY) return reply(401)
    const url = new URL(request.url)
    if (request.method === 'GET' && url.pathname === '/skills') {
      const entries = []
      let cursor
      do {
        const page = await env.PACKAGES.list({include:['customMetadata'], cursor, limit:500})
        for (const item of page.objects) {
          const key = path.exec('/skills/'+item.key.replace(/\.zip$/, ''))
          if (key && item.customMetadata?.sha256) entries.push({
            name:key[1], version:key[2], sha256:item.customMetadata.sha256
          })
        }
        cursor = page.truncated ? page.cursor : undefined
      } while (cursor && entries.length<2000)
      return reply(200,JSON.stringify(entries),{'Content-Type':'application/json'})
    }
    const match = path.exec(url.pathname)
    if (!match) return reply(404)
    const object = match[1]+'/'+match[2]+'.zip'
    if (write) {
      if (!request.body) return reply(400)
      const chunks = []
      let size = 0
      for await (const chunk of request.body) {
        size += chunk.byteLength
        if (size > limit) return reply(413)
        chunks.push(chunk)
      }
      if (!size) return reply(400)
      const data = await new Blob(chunks).arrayBuffer()
      if (!validPackage(data,match[1])) return reply(400)
      const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),
        b=>b.toString(16).padStart(2,'0')).join('')
      const saved = await env.PACKAGES.put(object,data,{
        onlyIf:{etagDoesNotMatch:'*'}, customMetadata:{sha256}
      })
      if (!saved && (await env.PACKAGES.head(object))?.customMetadata?.sha256 !== sha256)
        return reply(409)
      return reply(saved ? 201 : 200, JSON.stringify({sha256}),{'Content-Type':'application/json'})
    }
    if (request.method !== 'GET') return reply(405)
    const item = await env.PACKAGES.get(object)
    if (!item) return reply(404)
    return reply(200,item.body,{'Content-Type':'application/zip','X-Sha256':item.customMetadata.sha256})
  }
}

// Only the stored, single-root ZIP format emitted by the AgentPier packer.
// Check both the directory and local records before consuming an immutable version.
function validPackage(data, name) {
  try {
    const view = new DataView(data)
    const u16 = n => view.getUint16(n,true)
    const u32 = n => view.getUint32(n,true)
    const end = data.byteLength-22
    if (end < 0 || u32(end)!==0x06054b50 || u16(end+20)!==0) return false
    const count = u16(end+10)
    let central = u32(end+16), local = 0, skill = false
    if (count>256 || central+u32(end+12)!==end) return false
    const decoder=new TextDecoder('utf-8',{fatal:true})
    const seen=new Set()
    for (let i=0;i<count;i++) {
      if (u32(central)!==0x02014b50 || u32(local)!==0x04034b50 ||
          u32(central+42)!==local || u16(local+8)!==0 || u16(central+10)!==0 ||
          (u16(local+6)&~0x800)!==0 || u16(central+8)!==u16(local+6)) return false
      const length=u16(local+26), size=u32(local+18)
      if (!length || length!==u16(central+28) || u16(local+28) || u16(central+30) ||
          u16(central+32) || size!==u32(local+22) || size!==u32(central+20) ||
          size!==u32(central+24) || u32(local+14)!==u32(central+16)) return false
      const path=decoder.decode(new Uint8Array(data,local+30,length))
      if (path!==decoder.decode(new Uint8Array(data,central+46,length)) || path.length>240 ||
          /[:\\\x00]/.test(path) || seen.has(path.toLowerCase()) ||
          path.split('/').some(p=>!p || p.startsWith('.'))) return false
      seen.add(path.toLowerCase())
      const bytes=new Uint8Array(data,local+30+length,size)
      let crc=0xffffffff
      for(const b of bytes){
        crc^=b
        for(let j=0;j<8;j++) crc=(crc>>>1)^((crc&1)?0xedb88320:0)
      }
      if ((~crc>>>0)!==u32(local+14)) return false
      if(path.split('/').at(-1)==='SKILL.md'){
        if(path!=='SKILL.md') return false
        const doc=decoder.decode(bytes).replaceAll('\r\n','\n')
        const split=doc.indexOf('\n---\n',4)
        if(doc.length>65536 || !doc.startsWith('---\n') || split<0 || !doc.slice(split+5).trim()) return false
        const names=doc.slice(4,split).split('\n').filter(s=>/^name\s*:/.test(s))
        skill=names.length===1 && names[0].startsWith('name:') && names[0].slice(5).trim()===name
      }
      if(path==='agentpier.json'){
        const fields=JSON.parse(decoder.decode(bytes)).fields
        if(!Array.isArray(fields) || !fields.length || fields.length>4 ||
           fields.some(f=>!['host','path','scheme','port'].includes(f))) return false
      }
      local+=30+length+size
      central+=46+length
    }
    return skill && central===end && local===u32(end+16)
  } catch { return false }
}
