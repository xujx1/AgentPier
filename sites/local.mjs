// Local-only host for the identical registry Worker. No network-facing listener.
import {createServer} from 'node:http'
import {createHash,randomUUID} from 'node:crypto'
import {mkdir,open,link,unlink,readFile,readdir} from 'node:fs/promises'
import {join,dirname} from 'node:path'
import {createInterface} from 'node:readline'
import worker from './registry.mjs'

process.umask(0o077)
const input=createInterface({input:process.stdin})
const config=JSON.parse(await new Promise(resolve=>input.once('line',resolve)))
input.on('close',()=>process.exit(0))
const bucket=join(config.home,'registry')
const traces=join(config.home,'traces')
await Promise.all([bucket,traces].map(p=>mkdir(p,{recursive:true,mode:0o700})))
const sha=body=>createHash('sha256').update(body).digest('hex')

async function createOnce(file,body) {
  await mkdir(dirname(file),{recursive:true})
  const tmp=join(dirname(file),'.'+randomUUID())
  const handle=await open(tmp,'wx')
  try {
    await handle.writeFile(body)
    await handle.sync()
    await link(tmp,file)
    return true
  } catch(err) {
    if(err.code==='EEXIST') return false
    throw err
  } finally {
    await handle.close()
    await unlink(tmp)
  }
}
async function get(key) {
  try {
    const body=await readFile(join(bucket,key))
    return {key,body,customMetadata:{sha256:sha(body)}}
  } catch(err) {
    if(err.code==='ENOENT') return null
    throw err
  }
}
const env={
  READ_KEY:config.read, WRITE_KEY:config.write,
  PACKAGES:{
    get,head:get,
    async put(key,body,{onlyIf}){
      if (onlyIf.etagDoesNotMatch !== '*') throw Error()
      return await createOnce(join(bucket,key),new Uint8Array(body)) ? {key}: null
    },
    async list({limit,cursor}) {
      const keys=[]
      for(const dir of await readdir(bucket,{withFileTypes:true})) {
        if(!dir.isDirectory() || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(dir.name)) continue
        for(const file of await readdir(join(bucket,dir.name),{withFileTypes:true})) {
          if(file.isFile() && /^\d+\.\d+\.\d+\.zip$/.test(file.name)) keys.push(dir.name+'/'+file.name)
        }
      }
      keys.sort()
      const index=Number(cursor||0)
      const objects=[]
      for(const key of keys.slice(index,index+limit)){
        const entry=await get(key)
        if(entry) objects.push({key,customMetadata:entry.customMetadata})
      }
      return {objects,truncated:keys.length>index+limit,cursor:String(index+limit)}
    }
  }
}
async function observation(req,body){
  if(req.headers.authorization!=='Bearer '+config.trace) return new Response('{}',{status:401})
  const match=/^\/traces\/([0-9a-f]{32})$/.exec(req.url)
  if(match && req.method==='GET') {
    try { return new Response(await readFile(join(traces,match[1]+'.json'))) }
    catch { return new Response('{}',{status:404}) }
  }
  if(req.method!=='POST'||req.url!=='/api/public/otel/v1/traces') return new Response('{}',{status:404})
  const spans=JSON.parse(body).resourceSpans[0].scopeSpans[0].spans
  const id=spans[0].traceId
  if(!/^[a-f0-9]{32}$/.test(id)||!spans.every(s=>s.traceId===id)) throw Error()
  await createOnce(join(traces,id+'.json'),body)
  return new Response('{}')
}
const server=createServer(async(req,res)=>{
  try {
    const chunks=[]
    let size=0
    for await(const chunk of req){
      if((size+=chunk.length)>4194304) throw Error()
      chunks.push(chunk)
    }
    const body=Buffer.concat(chunks)
    const response=req.url.startsWith('/skills') ?
      await worker.fetch(new Request('http://127.0.0.1'+req.url,{
        method:req.method,headers:req.headers,body:req.method==='PUT'?body:undefined
      }),env) : await observation(req,body)
    res.writeHead(response.status,Object.fromEntries(response.headers))
    res.end(Buffer.from(await response.arrayBuffer()))
  } catch { res.writeHead(400);res.end('{}') }
})
server.listen(0,'127.0.0.1',()=>console.log(server.address().port))
