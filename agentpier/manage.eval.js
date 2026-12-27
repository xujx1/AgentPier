'use strict'
const evaluation = (() => {
  const tag = (s, c = '') => `<span class="tag ${c}">${s}</span>`,
    flag = (s, c = 'ok') => `<span class="state ${c}">${s}</span>`,
    btn = (s, a, c = 'action', disabled = false) =>
      `<button data-ev="${a}" class="${c}" ${disabled ? 'disabled' : ''}>${s}</button>`,
    link = (s, a) => btn(s, a, 'link'),
    go = (s, a) => link(s + ic('right', 15), a),
    tile = (i, c = 'lav') => `<span class="tile ${c}">${ic(i, 21)}</span>`,
    row = (a, b, c = '') => `<div class="between ${c}">${a}${b}</div>`,
    box = (title, content, extra = '') =>
      `<section class="panel box">${row('<h2>' + title + '</h2>', extra)}${content}</section>`,
    info = (arr) =>
      `<div class="info">${arr.map(([n, v]) => row('<span>' + n + '</span>', '<b>' + v + '</b>')).join('')}</div>`,
    num = (a, b, c) =>
      `<div><small>${a}</small><strong>${b}</strong><small>${c}</small></div>`,
    grid = (thead, rows) =>
      `<div class="eTable"><table><thead><tr>${thead.map((v) => `<th>${v}</th>`).join('')}</tr></thead><tbody>${rows.map(([a, r, cls = '']) => `<tr class="${cls}" ${a ? `data-ev="${a}"` : ''}>${r.map((v) => `<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`,
    sc = (n) =>
      n === null ? flag(tr('待回读'), 'busy') : flag(n + ` ${tr('分')}`, n ? 'ok' : 'fail')
  const select = (id, arr, ix, cl = '') =>
      `<select id="${id}" aria-label="${tr(id)}" class="${cl}">${arr.map((s, i) => `<option value="${i}" ${i === ix ? 'selected' : ''}>${s}</option>`).join('')}</select>`,
    field = (title, id, arr, ix = 0) =>
      `<label>${title}${select(id, arr, ix)}</label>`
  function head(title, sub, extra = '', sym = '') {
    return `<div class="row hero">${sym ? tile(sym) : ''}<div class="grow"><h1>${title}</h1><p>${sub}</p></div>${extra}</div>`
  }
  function plot() {
    const el = $('evLine')
    if (!el) return
    const a = points,
      w = el.clientWidth,
      h = 196,
      X = (i) => 39 + (i * (w - 55)) / Math.max(1, a.length - 1),
      Y = (y) => 11 + ((1 - y) * (h - 40)) / 1,
      ticks = src ? [1, 0.5, 0] : [1, 0.75, 0.5, 0.25, 0]
    const coords = a.map((d, i) =>
        d.value === null ? '' : `${X(i)} ${Y(d.value)}`,
      ),
      path = coords
        .map((d, i) => (d ? (coords[i - 1] ? 'L' : 'M') + d : ''))
        .join(' ')
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}"><defs><linearGradient id="area" x2="0%" y2="100%"><stop stop-color="#7961fa" stop-opacity=".22"/><stop offset="1" stop-color="#7259ff" stop-opacity=".01"/></linearGradient></defs>${ticks.map((t) => `<text y="${Y(t) + 4}">${src ? t : Math.round(t * 100) + '%'}</text><path d="M39 ${Y(t)}H${w - 16}" stroke="#e6e7f1" stroke-dasharray="3 4"/>`).join('')}${src ? '' : `<path d="${path}V${h - 29}H39Z" fill="url(#area)"/>`}<path d="${path}" stroke="#6951ed" fill="none" stroke-width="2.6" stroke-linejoin="round"/>${a.map((d, i) => `<g>${d.value === null ? '' : `<circle tabindex="0" role="button" aria-label="${d.date} ${d.value}" data-ev="point:${i}" cx="${X(i)}" cy="${Y(d.value)}" r="4.8" fill="#ffffff" stroke="#6951ed" stroke-width="2.6"/>`}${(i % (w < 470 ? (a.length > 7 ? 7 : 2) : a.length > 7 ? 4 : 1) === 0 && i < a.length - 2) || i === a.length - 1 ? `<text x="${X(i)}" y="${h - 3}" text-anchor="middle">${d.x}</text>` : ''}</g>`).join('')}</svg><output hidden></output>`
    const tip = el.querySelector('output')
    el.querySelectorAll('circle').forEach((c) => {
      const i = +c.dataset.ev.split(':')[1],
        d = a[i]
      c.onmouseenter = c.onfocus = () => {
        tip.innerHTML =
          d.date +
          '<br><b>' +
          (src
            ? `${tr('样本')} ` + (i + 1) + ' · ' + d.hit + ` ${tr('分')}`
            : d.hit + ' / ' + d.total + ` ${tr('命中')}`) +
          '</b>'
        tip.style.left = Math.max(65, Math.min(w - 66, X(i))) + 'px'
        tip.style.top = Y(d.value) + 'px'
        tip.hidden = false
      }
      c.onblur = c.onmouseleave = () => (tip.hidden = true)
      c.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          c.dispatchEvent(new MouseEvent('click', { bubbles: true }))
        }
      })
    })
  }
  const segment = (id, labels, sel) =>
    '<div class="segments">' +
    labels
      .map((x, i) => btn(x, id + ':' + i, i === sel ? 'chosen' : ''))
      .join('') +
    '</div>'
  const endpoint = '/console/evaluation',
    rules = { get word(){return tr('英文独立词命中')}, get text(){return tr('文本全等')}, get json(){return tr('JSON 全等')} },
    root = $('evaluation')
  const call = (action, args = {}) => api(endpoint, { action, ...args }),
    short = (k) => k.slice(0, 8),
    json = (x) => esc(typeof x === 'string' ? x : JSON.stringify(x)),
    summary = (x) => json(x?.input ?? x),
    version = (t) => `v${esc(t.version)} · LF #${t.remote}`,
    when = (x) =>
      x
        ? new Date(x).toLocaleString(locale, {
            month: '2-digit',
            day: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
            hour12: false,
          })
        : '—',
    pct = (v) => (v == null ? '—' : (v * 100).toFixed(1) + '%')
  let state,
    section = 'skills',
    name,
    remote,
    versions = [],
    dsid,
    bid,
    seq = 0,
    src = 1,
    tab = 0,
    range = 1,
    series = 0,
    records = [],
    points = [],
    filter = 0,
    poll,
    more = null
  const data = () => state.datasets.find((d) => d.id === dsid),
    batch = () => state.batches.find((b) => b.id === bid),
    pin = () => versions.find((t) => t.remote === remote),
    same = (t) =>
      t.name === name && t.remote === remote && t.sha256 === pin()?.sha256
  const dsLabel = (d) =>
      `${esc(d.name)} · ${short(d.id)}${d.cloud ? '' : ` ${tr('· 草稿')}`}`,
    dsPick = () =>
      select(
        '数据集快照',
        state.datasets.map(dsLabel),
        state.datasets.indexOf(data()),
        'eval-filter',
      )
  const empty = (s, cta = '', a = 'datasets') =>
    `<div class="blank"><h2>${s}</h2>${cta ? '<p></p>' + btn(cta, a) : ''}</div>`
  const notice = (s, c = 'lav') => `<div class="notice ${c}">${esc(s)}</div>`,
    versionTitle = (t) => version(t) + ' · ' + short(t.sha256 || tr('待核验'))
  function extend(arr) {
    for (const t of arr)
      if (!versions.some((x) => x.remote === t.remote))
        versions.push({
          ...t,
          sha256: installed.find(
            (x) => x.name === t.name && x.remote === t.remote,
          )?.sha256,
        })
  }
  async function open(id, n = name, r = remote) {
    clearTimeout(poll)
    const gen = ++seq
    section = id
    sectionNames.evaluation = id
    show('evaluation')
    root.innerHTML = `<p>${tr('正在读取评测记录…')}</p>`
    try {
      const need = ['skills', 'rules', 'scores'].includes(id)
      const [s, items] = await Promise.all([
        api(endpoint),
        need ? api('/console/catalog') : [],
        sync(),
      ])
      if (gen !== seq || view !== 'evaluation') return
      const item = n ? items.find((t) => t.name === n) : items[0]
      if (need && n && !item) {
        root.innerHTML = empty(tr('所选 Skill 已不可用，请重新选择。'),tr('返回版本库'),'catalog')
        return
      }
      if (!item && need) {
        root.innerHTML = empty(tr('Langfuse 中还没有 Skill'), tr('前往发布'), 'mcp')
        return
      }
      if (need) {
        const history = await api(
          '/console/catalog/' + item.name + '/' + item.latest,
        )
        if (item.name === n && r && r <= history.before)
          history.versions.push(
            ...(await api('/console/catalog/' + n + '/' + r)).versions,
          )
        if (gen !== seq || view !== 'evaluation') return
        if (r && !history.versions.some(t=>t.remote===r)) {
          root.innerHTML = empty(tr('所选版本已不可用，请重新选择。'),tr('返回版本库'),'catalog')
          return
        }
        directory = items
        name = item.name
        more = history.before
        versions = []
        extend(history.versions)
        remote =
          versions.find((t) => t.remote === r)?.remote ?? versions[0]?.remote
      }
      state = s
      if (!data()) dsid = state.datasets.at(-1)?.id
      if (!batch()) bid = state.batches.at(-1)?.id
      tab = 0
      render()
      if (s.busy && section === 'experiments') schedulePoll(gen)
    } catch (e) {
      if (gen === seq && view === 'evaluation')
        root.innerHTML = empty(tr('无法读取评测或版本目录'), tr('重新加载'), id)
    }
  }
  function schedulePoll(gen) {
    const current=()=>view==='evaluation' && section==='experiments' && gen===seq
    poll=setTimeout(async()=>{
      if(!current())return
      try {
        const fresh=await api(endpoint)
        if(!current())return
        // Keep the exact evidence and unsaved text while reviewing a dialog.
        if(!drawer.open){
          state=fresh
          render()
        }
      } catch {
        if(current())toast(tr('暂时无法更新实验状态，稍后重试'))
      }
      if(current() && (drawer.open||state.busy))schedulePoll(gen)
    },4000)
  }
  function side() {
    const b = state.bindings
      .filter((b) => same(b.target) && b.dataset === dsid)
      .at(-1)
    return (
      box(
        tr('Langfuse 版本'),
        '<div class="pad">' +
          versions
            .map((t) => {
              const used = tasks.filter(
                (x) => x.name === name && x.remote === t.remote,
              ).length
              return btn(
                `<span class="grow"><b>v${esc(t.version)}　<small>LF #${t.remote}</small></b><small>${counted(used, '个固定任务')}</small></span>${t.latest ? tag(tr('最新'), 'lav') : ''}${t.production ? tag(tr('生产'), 'ok') : ''}${ic(t.remote === remote ? 'check' : 'next', 16)}`,
                'version:' + t.remote,
                'vrow ' + (t.remote === remote ? 'ch' : ''),
              )
            })
            .join('') +
          '</div>' +
          (more ? btn(tr('加载更多'), 'more', 'action full') : ''),
        tag(counted(versions.length, '版')),
      ) +
      box(
        tr('评估设置'),
        `<div class="row pad">${tile('file')}<div class="grow"><b>${esc(data()?.name || tr('尚未选择数据集'))}</b><br><small>${data() ? `${counted(data().items.length, '条样本 ·')} ${data().items.filter((i) => i.critical).length} ${tr('条关键')}` : tr('先添加样本，再设置评分规则')}</small></div></div>` +
          info([
            [tr('评分规则'), esc(rules[records[0]?.rule || b?.rule] || tr('未设置'))],
            [tr('修订'), esc(records[0]?.revision || short(b?.revision || '—'))],
            [tr('新运行自动评分'), b?.enabled ? flag(tr('已开启')) : tag(tr('未开启'))],
          ]) +
          btn(ic('filter') + tr('管理评估设置'), 'rules', 'action full'),
        go(tr('数据集'), 'datasets'),
      )
    )
  }
  function quality() {
    if (!pin()) return empty(tr('此版本无法读取'), tr('返回版本库'), 'catalog')
    const t = pin(),
      source = state.scores.filter(
        (r) =>
          same(r.target) &&
          r.source === (src ? 'experiment' : 'online') &&
          Date.parse(r.time) >= Date.now() - (range ? 30 : 7) * 86400000,
      )
    const key = (r) => [r.dataset, r.revision, r.experiment].join('/')
    const keys = [
      ...new Map(source.map((r) => [key(r), r])).entries(),
    ].reverse()
    if (!keys[series]) series = 0
    const chosen = source.filter((r) => key(r) === keys[series]?.[0])
    if (chosen.length) dsid = chosen[0].dataset
    records = chosen
      .filter((r) => r.verified)
      .sort((a, b) => Date.parse(a.time) - Date.parse(b.time))
    const last = records.at(-1),
      count = records.length,
      hit = records.reduce((v, r) => v + r.value, 0)
    const skipped = state.skipped.filter(
      (r) =>
        same(r.target) &&
        Date.parse(r.time) >= Date.now() - (range ? 30 : 7) * 86400000,
    )
    points = []
    records.forEach((r, i) => {
      const day = new Date(r.time).toLocaleDateString(locale, {
        month: 'numeric',
        day: 'numeric',
      })
      if (src || points.at(-1)?.x !== day)
        points.push({
          date: when(r.time),
          x: src ? new Date(r.time).toTimeString().slice(0, 8) : day,
          ids: [],
          total: 0,
          hit: 0,
        })
      const g = points.at(-1)
      g.ids.push(i)
      g.total++
      g.hit += r.value
      g.value = g.hit / g.total
    })
    const chart = box(
      tr('评分趋势'),
      `<div class="row flow pad">${select('时间范围', [tr('近 7 天'), tr('近 30 天')], range, 'eval-filter')}${
        keys.length
          ? select(
              '评分分组',
              keys.map(
                ([k, r]) =>
                  `${esc(state.datasets.find((d) => d.id === r.dataset)?.name)} · ${short(r.dataset)} · ${rules[r.rule]} · ${short(r.revision)}${r.experiment ? ' · ' + short(r.experiment) : ''}`,
              ),
              series,
              'eval-filter',
            )
          : ''
      }</div>` +
        (last
          ? `<div class="nums">${num(tr('最近一条评分'), last.value + ' <i>/ 1</i>', when(last.time))}${num(tr('平均命中率'), pct(hit / count), counted(hit, '条命中'))}${num(tr('已评分样本'), count, tr('按运行去重'))}</div>` +
            row(
              `<span class="cap">${src ? tr('逐条得分') : tr('每日命中率')} · Langfuse</span>`,
              (src?'':link(tr('沉淀样本'),'curate'))+link(tr('刷新评分'), 'refresh'),
              'hr',
            ) +
            '<div class="lines" id="evLine"></div>'
          : empty(tr('当前范围暂无已核验评分'), tr('设置评估规则'), 'rules') +
            link(tr('重新回读'), 'refresh')) +
        (chosen.length > count
          ? notice(`${chosen.length - count} ${tr('条待核验，未计入趋势')}`)+
            (state.reviewer?'':chosen.filter(r=>r.retryable).map(r=>link(`${tr('核对并补送评分 ·')} `+short(r.id),'resend:'+r.id)).join(''))
          : ''),
      segment('src', [tr('线上运行'), tr('实验评分')], src),
    )
    const rows = records
      .map((r, i) => [
        'score:' + i,
        [
          summary(data()?.items[r.item]?.input),
          sc(r.value),
          when(r.time),
          link(tr('详情'), 'score:' + i),
        ],
      ])
      .reverse()
    const recent = box(
      tr('最近评分'),
      grid(
        [tr('样本输入'), tr('分数'), tr('评分时间'), tr('操作')],
        filter ? rows.filter((r) => r[1][1].includes('fail')) : rows,
      ),
      segment('filter', [tr('全部'), tr('未命中')], filter),
    )
    const issues =
      !src && skipped.length
        ? box(
            tr('未评分的运行'),
            grid(
              [tr('时间'), tr('运行'), tr('原因')],
              skipped
                .reverse()
                .map((x) => [
                  'trace:' + x.trace,
                  [
                    when(x.time),
                    link(short(x.trace), 'trace:' + x.trace),
                    esc(
                      {
                        failed: tr('执行失败'),
                        unmatched: tr('未匹配样本'),
                        unscored: tr('缺少答案或输出格式不符'),
                        trace: tr('追踪未送达'),
                      }[x.reason] || x.reason,
                    ),
                  ],
                ]),
            ),
          )
        : ''
    const primary =
      tab === 0
        ? chart + recent + issues
        : tab === 1
          ? box(
              tr('版本信息'),
              `<p class="pad">${version(t)}</p><pre>${esc(t.sha256 || tr('待核验文件摘要'))}</pre>` +
                btn(tr('文件预览与部署'), 'deploy'),
            )
          : box(
              tr('固定任务'),
              grid(
                [tr('任务名称'), tr('版本')],
                tasks
                  .filter(same)
                  .map((x) => [
                    'task:' + x.id,
                    [link(esc(taskName(x)), 'task:' + x.id), version(x)],
                  ]),
              ),
            )
    return (
      head(
        esc(templateName(name)),
        esc(name) + '　/　' + versionTitle(t),
        btn(ic('play') + tr('对照实验'), 'experiments', 'action primary'),
        'globe',
      ) +
      row(
        '<div class="band">' +
          [tr('质量评测'), tr('版本信息'), tr('固定任务')]
            .map((s, i) => btn(s, 'tab:' + i, i === tab ? 'here' : ''))
            .join('') +
          '</div>',
        select(
          '选择 Skill',
          directory.map((x) => esc(x.name)),
          directory.findIndex((x) => x.name === name),
          'eval-filter',
        ),
      ) +
      `<div class="rail"><div>${primary}</div><div>${side()}</div></div>`
    )
  }
  function datasets() {
    if(state.configured===false)return empty(tr('请先配置 Langfuse 项目，再保存样本。'),tr('查看运行环境'),'environment')
    const d = data()
    return (
      head(
        tr('数据集'),
        tr('Langfuse Datasets · 通过快照固定评测输入和预期输出'),
        btn(tr('从 Langfuse 选择'), 'cloud') +
          btn(ic('up') + tr('导入样本'), 'import', 'action primary'),
      ) +
      (!d
        ? empty(tr('暂无数据集'), tr('读取 Langfuse'), 'cloud')
        : box(
            dsLabel(d),
            `<p class="pad">${counted(d.items.length, '条样本 ·')} ${counted(state.lineage?.[d.id]?.length || 0, '条来源运行 ·')} ${d.items.filter((x) => x.critical).length} ${tr('条关键')}</p><div class="row flow pad">${btn(tr('评估设置'), 'rules')}${d.cloud ? btn(tr('发起实验'), 'create', 'action primary') : btn(tr('确认上传至 Langfuse'), 'publish', 'action primary')}</div>` +
              grid(
                [tr('输入'), tr('预期输出'), tr('等级'), tr('查看')],
                d.items.map((x, i) => [
                  'item:' + i,
                  [
                    summary(x.input),
                    json(x.expectedOutput ?? '—'),
                    x.critical ? tag(tr('关键'), 'lav') : tag(tr('普通')),
                    link(tr('详情'), 'item:' + i),
                  ],
                ]),
              ),
            dsPick(),
          ))
    )
  }
  function settings() {
    const d = data(),
      b = state.bindings
        .filter((x) => same(x.target) && x.dataset === dsid)
        .at(-1)
    if (!pin() || !d) return empty(tr('请先选择版本和数据集'), tr('选择数据集'))
    return (
      head(
        tr('评估设置'),
        tr('规则可跨 Skill 复用。变更会保留旧修订和评分。'),
        btn(tr('保存设置'), 'save', 'action primary'),
      ) +
      `<div class="rail"><div>` +
      box(
        tr('评估目标'),
        `<div class="egrid">${field(
          'Skill',
          '选择 Skill',
          directory.map((t) => esc(t.name)),
          directory.findIndex((x) => x.name === name),
        )}${field(tr('Langfuse 版本'), '版本', versions.map(versionTitle), versions.indexOf(pin()))}<label>${tr('数据集快照')}${dsPick()}</label>${field(tr('自动评分规则'), '规则', Object.values(rules), Math.max(0, Object.keys(rules).indexOf(b?.rule)))}</div>` +
          row(
            `<div><b>${tr('自动评分')}</b><p>${tr('仅匹配生效后的新运行和相同输入。授权范围为当前版本已绑定的')} ${tasks.filter(same).length}${locale==='en'?'.':' 个任务。'}</p></div>`,
            segment('auto', [tr('关闭'), tr('开启')], +!!b?.enabled),
          ) +
          notice(
            tr('开启后会向 Langfuse 写入评分与定位信息。普通运行的输入和输出留在工作空间。'),
          ),
      ) +
      box(
        tr('设置记录'),
        grid(
          [tr('修订'), tr('目标'), tr('规则'), tr('状态')],
          state.bindings
            .slice()
            .reverse()
            .map((x) => [
              '',
              [
                short(x.revision),
                esc(x.target.name) + ' · ' + version(x.target),
                rules[x.rule],
                x.enabled ? flag(tr('开启')) : tag(tr('关闭')),
              ],
            ]),
        ),
      ) +
      `</div><div>${box(tr('规则试算'), `<p class="pad">${summary(d.items[0].input)}<br>${tr('预期')}　${json(d.items[0].expectedOutput)}</p><label>${tr('模型输出')}<textarea id="trial" rows="3"></textarea></label><div id="tested" class="notice lav">${tr('试算不会写入云端。')}</div>` + btn(tr('试算得分'), 'test', 'action full'))}${box(tr('评分回读'), `<p class="pad">${tr('只有回读核验通过的分数才进入趋势。输入不匹配、执行失败或缺少答案时保留未评分原因。')}</p>`, go(tr('评分趋势'), 'scores'))}</div></div>`
    )
  }
  function experiments() {
    const b = batch(),
      d = state.datasets.find((x) => x.id === b?.dataset),
      r = b?.report
    const h = head(
      tr('对照实验'),
      b
        ? `${esc(b.targets[0].name)}　/　${dsLabel(d)}　/　${short(b.id)}`
        : tr('同一数据集、两个版本、同一规则'),
      btn(tr('新建实验'), 'create', 'action primary'),
    )
    if (!b) return h + empty(tr('暂无已授权的实验'), tr('从数据集开始'))
    const status = b.status==='running' && state.busy
      ? tr('执行中')
      : {
          interrupted: tr('执行中断，未知结果不会自动重跑'),
          running: tr('执行状态待核验'),
          completed: tr('运行完成'),
        }[b.status] || tr('待执行')
    const pick = select(
      '实验记录',
      state.batches.map((x) => esc(x.targets[0].name) + ' · ' + short(x.id)),
      state.batches.indexOf(b),
      'eval-filter',
    )
    const actions =
      btn(tr('回读结果'), 'verify', 'action', state.busy) +
      (!b.status || (!state.busy && b.status!=='completed' && b.reserved===b.progress)
        ? btn(b.status?tr('继续未完成项'):tr('核对并执行'), 'confirm', 'action primary', state.busy||state.reviewer||b.executable===false)
        : btn(
            b.review ? tr('已送审') : tr('提交复核'),
            'submit',
            'action primary',
            !r?.eligible || b.review || state.busy || state.reviewer,
          ))
    return (
      h +
      box(
        tr('对照结果'),
        `<div class="nums">${num(`${tr('基线 ·')} ` + version(b.targets[0]), pct(r?.baseline), short(b.targets[0].sha256))}${num(`${tr('候选 ·')} ` + version(b.targets[1]), pct(r?.candidate), short(b.targets[1].sha256))}${num(tr('评分回读'), (r?.rows.filter((x) => x.verified).length || 0) + ' <i>/ ' + b.budget + '</i>', counted(b.progress, '次执行完成'))}</div>` +
          row(
            `<small>Pi · ${esc(b.model)}　/　${rules[b.rule]}　/　${status}</small>`,
            '<div class="row">' + actions + '</div>',
          ) +
          (state.reviewer?notice(tr('复核身份仅可核对证据和作出审核决定。')):'')+
          (state.busy&&b.status!=='running'?notice(tr('其他实验正在执行，完成后可操作。')):'')+
          (b.executable===false&&b.status!=='completed'?notice(tr('模型已变更，请重新授权实验。')):'')+
          notice(
            r?.eligible
              ? tr('符合送审条件，仍需人工复核。')
              : r?.reasons.join('、') ||
                  tr('全部运行成功、评分齐全、候选至少 80%、不低于基线且关键样本无退化才可送审。'),
            r?.eligible ? 'ok' : r ? 'fail' : 'lav',
          ),
        pick,
      ) +
      box(
        tr('逐条对照'),
        grid(
          [tr('样本'), tr('预期'), tr('基线输出'), tr('候选输出'), tr('变化'), tr('评分时间')],
          d.items
            .map((x, i) => {
              const [a, c] = [0, 1].map((side) =>
                r?.rows.find((o) => o.side === side && o.index === i),
              )
              const out = (o) => (o ? json(o.output) + '　' + sc(o.value) : '—')
              const diff = a?.verified && c?.verified ? c.value - a.value : null
              return [
                'pair:' + i,
                [
                  summary(x.input) +
                    (x.critical ? ' ' + tag(tr('关键'), 'lav') : ''),
                  json(x.expectedOutput),
                  out(a),
                  out(c),
                  diff === null
                    ? tr('待核验')
                    : diff === 0
                      ? tr('持平')
                      : diff > 0
                        ? tag(tr('提升'), 'ok')
                        : tag(tr('退化'), 'fail'),
                  when(c?.time),
                ],
                diff < 0 ? 'alert' : '',
              ]
            })
            .sort((a, b) => b[2].localeCompare(a[2])),
        ),
        go(tr('发布审核'), 'reviews'),
      )
    )
  }
  function reviews() {
    const rows = state.batches.filter((x) => x.review)
    return (
      head(tr('发布审核'), tr('复核时重新校验证据，审核记录不会改动生产标签。')) +
      box(
        tr('复核队列'),
        rows.length
          ? grid(
              [tr('实验'), tr('候选版本'), tr('送审时间'), tr('状态'), tr('操作')],
              rows.map((b) => [
                'report:' + b.id,
                [
                  short(b.id),
                  version(b.targets[1]),
                  when(b.review.time),
                  b.decision
                    ? tag(b.decision.decision === 'approved' ? tr('通过') : tr('驳回'))
                    : flag(tr('待复核'), 'busy'),
                  link(tr('核对证据'), 'report:' + b.id),
                ],
              ]),
            )
          : empty(tr('暂无复核记录'), tr('查看对照实验'), 'experiments'),
      ) +
      (!state.reviewer ? notice(tr('当前身份不具备独立复核权限。')) : '')
    )
  }
  function render() {
    if (view !== 'evaluation') return
    root.innerHTML =
      (state.warning ? notice(tr(state.warning), 'fail') : '') +
      {
        skills: quality,
        scores: quality,
        datasets,
        rules: settings,
        experiments,
        reviews,
      }[section]()
    if ($('evLine')) plot()
  }
  const pop = (t, body, f = '') =>
      panel(t, '<div class="eval-fields">' + body + '</div>', f),
    code = (o) => `<pre>${esc(JSON.stringify(o, null, 2))}</pre>`,
    chosenRule = () => Object.keys(rules)[+$('规则').value]
  async function act(a, id, b) {
    const i = Number(id),
      d = data(),
      e = batch()
    if (
      [
        'datasets',
        'rules',
        'scores',
        'experiments',
        'reviews',
        'skills',
      ].includes(a)
    )
      return open(a)
    if (a === 'environment') return environment()
    if (a === 'resend'){
      if(!confirm(tr('先回读 Langfuse。仅当云端仍无记录时按原编号补送评分，不会重新调用模型。')))return
      await call('resend',{id})
      return open(section)
    }
    if (a === 'catalog') return catalog()
    if (a === 'mcp') return mcp()
    if (a === 'deploy') return selectRelease(pin())
    if (a === 'task') return openTask(taskBy(id))
    if (a === 'trace') return details(id)
    if (a === 'version') {
      remote = i
      series = 0
      tab = 0
    }
    if (a === 'tab') tab = i
    if (a === 'src') {
      src = i
      filter = 0
      series = 0
    }
    if (a === 'filter') filter = i
    if (a === 'auto') {
      b.parentNode.outerHTML = segment('auto', [tr('关闭'), tr('开启')], i)
      return
    }
    if (a === 'more') {
      const gen = seq,
        r = await api('/console/catalog/' + name + '/' + more)
      if (gen !== seq) return
      extend(r.versions)
      more = r.before
    }
    if (a === 'score' || a === 'point') {
      const ids = a === 'score' ? [i] : points[i].ids
      return pop(
        tr('评分详情'),
        ids
          .map((n) => {
            const r = records[n],
              x = d.items[r.item]
            return (
              `<h3>${version(r.target)} · ${sc(r.value)}</h3><p>${when(r.time)} · Langfuse · ${rules[r.rule]}</p>` +
              code(x) +
              `<p>Trace　${esc(r.trace)}</p><p>Score　${esc(r.id)}</p>` +
              (r.source === 'online'
                ? link(tr('查看运行'), 'trace:' + r.trace)
                : link(tr('查看实验'), 'report:' + r.grant))
            )
          })
          .join(''),
      )
    }
    if (a === 'item') return pop(tr('样本详情'), code(d.items[i]))
    if (a === 'pair')
      return pop(
        tr('逐条证据'),
        code(state.datasets.find((x) => x.id === e.dataset).items[i]) +
          [0, 1]
            .map((side) => {
              const o = e.report?.rows.find(
                (r) => r.side === side && r.index === i,
              )
              return (
                '<h3>' +
                version(e.targets[side]) +
                '</h3>' +
                (o
                  ? code({
                      output: o.output,
                      score: o.value,
                      time: o.time,
                      trace: o.trace,
                      experiment: o.experiment,
                    })
                  : `<p>${tr('尚无结果')}</p>`)
              )
            })
            .join(''),
      )
    if (a === 'test') {
      const r = await call('trial', {
        rule: chosenRule(),
        output: $('trial').value,
        expected: d.items[0].expectedOutput,
      })
      text('tested', r.value === null ? tr('格式无效或缺少答案') : r.value + ` ${tr('分')}`)
      return
    }
    if (a === 'save') {
      if (!pin().sha256) {
        await api('/console/langfuse', { name, remote, version: pin().version })
        await sync()
        pin().sha256 = installed.find(
          (x) => x.name === name && x.remote === remote,
        )?.sha256
      }
      await call('bind', {
        target: pin(),
        tasks: tasks.filter(same).map((t) => t.id),
        dataset: d.id,
        rule: chosenRule(),
        enabled: !!root.querySelector('[data-ev="auto:1"].chosen'),
      })
      toast(tr('已保存新修订'))
      return open('rules')
    }
    if (a === 'curate') {
      const chosen=records.filter(r=>!filter||r.value===0)
      if(!chosen.length)return toast(tr('当前筛选没有可沉淀的样本'))
      const latest=[...new Map(chosen.map(r=>[r.item,r])).values()]
      return pop(tr('核对标准答案'),
      `<p>${tr('按当前筛选提取原始样本，相同输入保留最近一次来源。总计最多 100 条。')}</p>`+code(latest.map(r=>data().items[r.item]))+
      '<input type="hidden" id="scoreIds" value="'+esc(JSON.stringify(latest.map(r=>r.id)))+'">'+
      `<label>${tr('新数据集名称')}<input id="dsname"></label><label>${tr('补充样本（JSON 数组）')}<textarea id="samples" rows="4">[]</textarea></label>`,
      btn(tr('生成预览'),'collect','action primary'))
    }
    if (a === 'collect'){
      dsid=(await call('curate',{name:val('dsname'),scores:JSON.parse(val('scoreIds')),items:JSON.parse(val('samples'))})).id
      return open('datasets')
    }
    if (a === 'import')
      return pop(
        tr('导入样本'),
        `<label>${tr('数据集名称')}<input id="dsname"></label><label>${tr('JSON 数组')}<textarea id="samples" rows="10" placeholder=\'[{"input":{"url":"https://example.org","input":"…"},"expectedOutput":"…","critical":false}]\'></textarea></label><p>${tr('请先检查是否包含敏感内容。预览仅保存到工作空间。')}</p>`,
        btn(tr('校验并预览'), 'preview', 'action primary'),
      )
    if (a === 'preview') {
      const x = await call('preview', {
        name: val('dsname'),
        items: JSON.parse(val('samples')),
      })
      dsid = x.id
      return open('datasets')
    }
    if (a === 'publish')
      return pop(
        tr('确认外发'),
        `<p>${tr('目的地为当前产品 Langfuse 项目。共')} ${d.items.length} ${tr('条样本，包含输入、答案和关键标记。')}</p>` +
          code(d.items),
        btn(tr('确认发布'), 'send', 'action primary'),
      )
    if (a === 'send') {
      dsid = (await call('publish', { id: d.id, confirm: true })).id
      return open('datasets')
    }
    if (a === 'cloud') {
      const r = await call('datasets')
      return pop(
        tr('Langfuse 数据集'),
        r
          .map((x) =>
            btn(
              esc(x.name),
              'load:' + encodeURIComponent(x.name),
              'action full',
            ),
          )
          .join('') || `<p>${tr('暂无云端数据集')}</p>`,
      )
    }
    if (a === 'load') {
      dsid = (await call('load', { name: decodeURIComponent(id) })).id
      return open('datasets')
    }
    if (a === 'create') {
      if (!d) return open('datasets')
      return pop(
        tr('选择已授权对照'),
        `<h3>${dsLabel(d)}</h3><p>${tr('选择已核准的版本组合。新组合须由服务管理员核准模型、样本与调用额度。')}</p>` +
          state.batches
            .filter((x) => x.dataset === d.id)
            .map((x) =>
              btn(
                esc(x.targets[0].name) +
                  ' · ' +
                  x.targets.map(version).join(' → '),
                'report:' + x.id,
                'action full',
              ),
            )
            .join('') +
          code({
            dataset: d.id,
            targets: installed
              .filter((x) => x.remote)
              .map((x) => [x.name, x.remote]),
            rules: Object.keys(rules),
          }),
        btn(tr('更换数据集'), 'datasets'),
      )
    }
    if (a === 'report') {
      bid = id
      await open('experiments')
      if (batch()?.review && state.reviewer && !batch().decision)
        return pop(
          tr('独立复核'),
          code(batch().review) +
            `<label>${tr('理由')}<textarea id="reasonText"></textarea></label>`,
          btn(tr('驳回'), 'decide:rejected') +
            btn(tr('批准'), 'decide:approved', 'action primary'),
        )
      if (batch()?.decision) return pop(tr('审核记录'), code(batch().decision))
      return
    }
    if (a === 'confirm')
      return pop(
        tr('核对实验范围'),
        info([
          [tr('基线'), versionTitle(e.targets[0])],
          [tr('候选'), versionTitle(e.targets[1])],
          [tr('数据集'), dsLabel(state.datasets.find((x) => x.id === e.dataset))],
          [tr('模型'), esc(e.model)],
          [tr('调用上限'), locale === 'en' ? `${e.budget} total · ${e.budget - e.reserved} remaining` : `${e.budget} 次，剩余 ${e.budget - e.reserved} 次`],
        ]) +
          notice(
            tr('百炼将收到已授权 Skill 和输入，Langfuse 将收到实验结果和分数。执行状态未知时不自动重跑。'),
          ),
        btn(tr('确认执行'), 'start', 'action primary'),
      )
    if (a === 'start') {
      await call('start', { id: e.id, confirm: true })
      return open('experiments')
    }
    if (a === 'submit' || a === 'decide') {
      await call(a, {
        id: e.id,
        digest: e.report.digest,
        ...(a === 'decide' ? { decision: id, reason: val('reasonText') } : {}),
      })
      return open('reviews')
    }
    if (a === 'refresh' || a === 'verify') {
      const g = ++seq
      root.innerHTML = `<p>${tr('正在回读 Langfuse…')}</p>`
      try {
        const fresh = await call('refresh', a === 'verify' ? { id: e.id } : {})
        if (g !== seq) return
        state = { ...fresh, reviewer: state.reviewer }
      } catch {
        if (g === seq)
          root.innerHTML = empty(tr('回读失败，未展示旧分'), tr('重新回读'), a)
        return
      }
    }
    render()
  }
  document.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-ev]')
    if (
      !b ||
      b.disabled ||
      (!root.contains(b) && !b.closest('#drawer .eval-fields,#drawer #df'))
    )
      return
    const [op, id] = b.dataset.ev.split(':')
    try {
      b.disabled = true
      await act(op, id, b)
    } catch (err) {
      notify(err.message, true)
    } finally {
      b.disabled = false
    }
  })
  root.onchange = (e) => {
    const i = +e.target.value
    switch (e.target.id) {
      case '选择 Skill':
        return open(section, directory[i].name, directory[i].latest)
      case '版本':
        remote = versions[i].remote
        break
      case '数据集快照':
        dsid = state.datasets[i].id
        break
      case '时间范围':
        range = i
        break
      case '评分分组':
        series = i
        break
      case '实验记录':
        bid = state.batches[i].id
        break
      default:
        return
    }
    render()
  }
  window.addEventListener('resize', () => {
    if (view === 'evaluation') plot()
  })
  for (const id of ['datasets', 'rules', 'scores', 'experiments', 'reviews'])
    on(navIds[id], () => open(id))
  function translate() {
    if (!root.querySelector('h1') || !state) return open(section)
    const fields = Array.from(root.querySelectorAll('input,select,textarea'), el =>
      [el.id, el.type === 'checkbox' ? 'checked' : 'value', el.type === 'checkbox' ? el.checked : el.value])
    show('evaluation')
    render()
    for (const [id, key, value] of fields) {
      if (id && $(id) && root.contains($(id))) $(id)[key] = value
    }
  }
  return { open, translate }
})()
