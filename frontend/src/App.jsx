import { useCallback, useEffect, useState } from 'react'

const tabs = ['片册厅', '验收档', '线态板', '寄存墙', '对谈席', '节拍卷', '综合闸', '试炼单', '运行灯']
const REQUIRED_DRILLS = ['B01', 'B10', 'B12', 'B08']
const DRILL_TITLES = { B01: '身份读回', B10: '版本读回', B12: '忙灯收口', B08: '整包仿真收口' }

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

function Check({ ok }) {
  return <span className={`check-dot ${ok ? 'yes' : 'no'}`}>{ok ? '✓' : '✗'}</span>
}

function RoundBar({ rnd, extra }) {
  if (!rnd) return null
  return (
    <div className="round-bar">
      <span className="round-id">同轮 {rnd.轮次id || '-'}</span>
      <span className="round-cell">
        身份整字节 <b className="mono">{rnd.身份?.主端整字节 ?? rnd.身份主端整字节 ?? '-'}</b>
        <Badge ok={rnd.身份?.同轮相等 ?? rnd.同轮一致} text={rnd.身份?.同轮相等 ?? rnd.同轮一致 ? '墙=主端 A5' : '不一致'} />
      </span>
      <span className="round-cell">
        版本整字节 <b className="mono">{rnd.版本?.主端整字节 ?? rnd.版本主端整字节 ?? '-'}</b>
        <Badge ok={rnd.版本?.同轮相等 ?? rnd.同轮一致} text={rnd.版本?.同轮相等 ?? rnd.同轮一致 ? '墙=主端 31' : '不一致'} />
      </span>
      {extra}
    </div>
  )
}

function EvidenceCard({ item, onOpenDoc }) {
  const a = item.内容 || {}
  const isRed = item.态 === '红'
  return (
    <div className={`ev-card ${isRed ? 'red' : 'green'}`}>
      <div className="ev-head">
        <span className={`state-tag ${isRed ? 'red' : 'green'}`}>{item.态}态片况</span>
        <b>{item.名称}</b>
        <span className="muted">{item.时刻}</span>
      </div>
      {isRed && a.汇总 && (
        <div className="ev-body">
          <p className="ev-conclusion">{a.结论}</p>
          <div className="kv compact">
            <div className="card"><div className="k">检查失败</div><div className="v bad-text">{a.汇总.失败数}/{a.汇总.检查数}</div></div>
            <div className="card"><div className="k">身份错位</div><div className="v mono">{a.头条错位?.身份?.期望}→<span className="bad-text">{a.头条错位?.身份?.主端采到}</span></div></div>
            <div className="card"><div className="k">版本错位</div><div className="v mono">{a.头条错位?.版本?.期望}→<span className="bad-text">{a.头条错位?.版本?.主端采到}</span></div></div>
            <div className="card"><div className="k">耗时</div><div className="v">{a.汇总.耗时毫秒}ms</div></div>
          </div>
          <div className="scroll mini">
            <table>
              <thead><tr><th>检查点</th><th>模式</th><th>期望</th><th>主端采到</th></tr></thead>
              <tbody>
                {(a.错位记录 || []).map((r, i) => (
                  <tr key={i}>
                    <td>{r.检查点}</td><td>{r.时序档}</td><td className="mono">{r.期望}</td>
                    <td className="mono bad-text"><b>{r.主端采到}</b></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {!isRed && a.核心结论 && (
        <div className="ev-body">
          <p className="ev-conclusion">{a.结论}</p>
          <div className="kv compact">
            <div className="card"><div className="k">身份读回</div><div className="v mono ok-text">{a.核心结论.身份读回整字节}</div></div>
            <div className="card"><div className="k">版本读回</div><div className="v mono ok-text">{a.核心结论.版本读回整字节}</div></div>
            <div className="card"><div className="k">RBREC 笔数</div><div className="v">{a.核心结论.RBREC笔数}</div></div>
            <div className="card"><div className="k">安静笔数</div><div className="v">{a.核心结论.释放安静笔数}</div></div>
          </div>
          <div className="scroll mini">
            <table>
              <thead><tr><th>读段</th><th>模式</th><th>址</th><th>寄存器</th><th>墙面</th><th>主端</th><th>期望</th><th></th></tr></thead>
              <tbody>
                {(a.读回记录 || []).map((r, i) => (
                  <tr key={i}>
                    <td>{r.读段}</td><td>{r.时序档}</td><td className="mono">{r.地址}</td>
                    <td>{r.寄存器名}</td><td className="mono">{r.墙面值}</td>
                    <td className="mono"><b>{r.主端读回}</b></td><td className="mono">{r.期望值}</td>
                    <td><Check ok={r.通过} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="ev-four">
            {REQUIRED_DRILLS.map((c) => (
              <span key={c} className="four-chip">
                {DRILL_TITLES[c]} <Check ok={!!a.试炼单四项必勾?.[c]} />
              </span>
            ))}
          </div>
        </div>
      )}
      <div className="ev-foot">
        <span className="muted">{item.文件}</span>
        {item.md文件 && <button className="action secondary tiny" onClick={() => onOpenDoc(item.md文件)}>查看片况文书</button>}
        <button className="action secondary tiny" onClick={() => onOpenDoc(item.文件)}>查看 JSON</button>
      </div>
    </div>
  )
}

function PathCard({ title, path }) {
  if (!path) return null
  return (
    <div className="path-card">
      <div className="path-head">
        <b>{title}</b>
        <Badge ok={path.同轮可核} text={path.同轮可核 ? '同轮可核' : '同轮失败'} />
        <span className="muted mono">{path.同轮轮次id}</span>
      </div>
      <ol className="step-list">
        {path.步骤.map((s) => (
          <li key={s.序} className={s.通过 ? 'step pass' : 'step fail'}>
            <span className="step-no">{s.序}</span>
            <div className="step-body">
              <div className="step-line">
                <b>{s.面}</b>
                <span className="muted mono">{s.接口}</span>
                <Check ok={s.通过} />
              </div>
              <div className="step-concl">{s.结论}</div>
              <div className="step-vals">
                {Object.entries(s.取值 || {}).slice(0, 4).map(([k, v]) => (
                  <span key={k} className="val-chip">{k}: {typeof v === 'object' ? JSON.stringify(v).slice(0, 80) : String(v)}</span>
                ))}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('验收档')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [lines, setLines] = useState(null)
  const [regs, setRegs] = useState(null)
  const [wave, setWave] = useState(null)
  const [dialog, setDialog] = useState(null)
  const [limits, setLimits] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [drillBatchTime, setDrillBatchTime] = useState('')
  const [exportText, setExportText] = useState('')
  const [evidence, setEvidence] = useState([])
  const [reports, setReports] = useState([])
  const [acceptance, setAcceptance] = useState(null)
  const [negResult, setNegResult] = useState(null)
  const [docView, setDocView] = useState(null)

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadEvidence = useCallback(async () => {
    const r = await api('/api/evidence')
    setEvidence(r.证据 || [])
    setReports(r.报告 || [])
    if (r.最近报告) setAcceptance(r.最近报告)
  }, [])

  const loadPersistedDrills = useCallback(async () => {
    try {
      const r = await api('/api/drills/results')
      const b = r.批次
      if (b && Array.isArray(b.明细) && b.明细.length) {
        setDrillRows(b.明细)
        setDrillBatchTime(b.时刻 || '')
      }
    } catch { /* 尚无批次 */ }
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '运行灯' || name === '片册厅' || name === '验收档') await refreshStatus()
        if (name === '片册厅') setCatalog(await api('/api/catalog'))
        if (name === '线态板') {
          setLines(await api('/api/lines'))
          setWave(await api('/api/wave'))
        }
        if (name === '对谈席') {
          setDialog(await api('/api/dialog'))
          setWave(await api('/api/wave'))
        }
        if (name === '寄存墙') setRegs(await api('/api/regs'))
        if (name === '节拍卷') setWave(await api('/api/wave'))
        if (name === '综合闸') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '试炼单') {
          const d = await api('/api/drills')
          setDrills(d.试炼 || [])
          await loadPersistedDrills()
        }
        if (name === '验收档') await loadEvidence()
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus, loadEvidence, loadPersistedDrills],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setWave({ 节拍: r.仿真?.节拍 || [], 摘要: r.仿真?.日志摘要, 通过: r.仿真?.通过, 轮次id: r.轮次 })
      setLimits(r.门槛)
      setFlash(r.仿真?.日志摘要 || '仿真完成')
      await refreshStatus()
      if (tab === '线态板') setLines(await api('/api/lines'))
      if (tab === '对谈席') setDialog(await api('/api/dialog'))
      if (tab === '寄存墙') setRegs(await api('/api/regs'))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setLimits(r.门槛)
      setFlash(r.综合?.说明 || '综合完成')
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      const row = r.结果
      setDrillRows((prev) => {
        const rest = prev.filter((x) => x.编号 !== row.编号)
        return [...rest, row]
      })
      setFlash(`${row.标题} · ${row.核对通过 ? '通过' : '未过'} · ${row.说明_核对 || row.说明}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setDrillBatchTime(r.时刻 || '')
      setLimits(r.门槛)
      setFlash(`整批试炼 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setFlash(r.整包通过 ? `片况摘要已导出（${r.轮次id}）· 两笔整字节 ${r.读回字节?.身份}/${r.读回字节?.版本} · 门闩齐绿` : '片况摘要已导出 · 仍有门闩未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAcceptance() {
    setBusy(true)
    setFlash('整轮验收进行中：红态复现 → 绿轮仿真/综合 → 十二试炼 → 负例 → 双路径 → 留证，约 50 秒…')
    try {
      const r = await api('/api/acceptance/run', { method: 'POST' })
      setAcceptance(r)
      setFlash(r.整轮通过 ? `整轮验收通过 · ${r.耗时毫秒}ms · 红/绿证据已留存，时刻不叠` : '整轮验收存在红项，见验收档判定表')
      await Promise.all([loadEvidence(), refreshStatus(), loadPersistedDrills()])
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runNegative() {
    setBusy(true)
    setFlash('正在跑两个负例守卫（安静 mutant / 锁存 mutant）…')
    try {
      const r = await api('/api/negative/run', { method: 'POST' })
      setNegResult(r)
      setFlash(r.全部负例被拦截 ? '两个负例均被守卫正确判红' : '负例守卫存在漏网！')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function openDoc(path) {
    try {
      const r = await api(`/api/evidence/content?path=${encodeURIComponent(path)}`)
      setDocView({ path, text: r.内容 })
    } catch (e) {
      setFlash(String(e.message || e))
    }
  }

  const latestOverall = acceptance?.整轮通过
  const fourMap = {}
  drillRows.forEach((r) => { fourMap[r.编号] = r.核对通过 })

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>片从</h1>
          <span>串行从片观测台 · miso-phase-skew 验收轮</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          <span className="chip">试炼 {status?.试炼次数 ?? 0}</span>
          <span className={`chip ${latestOverall === true ? 'on' : latestOverall === false ? 'off' : ''}`}>
            验收 {latestOverall === true ? '绿' : latestOverall === false ? '红' : '未跑'}
          </span>
        </div>
      </header>

      <nav className="nav-rail">
        {tabs.map((name) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            {name}
            {name === '验收档' && latestOverall === true && <span className="nav-dot green" />}
          </button>
        ))}
      </nav>

      <main className="main">
        {flash && <div className="flash">{flash}</div>}

        {tab === '片册厅' && (
          <section className="panel">
            <h2>片册厅</h2>
            <p className="lead">四套时序档从片实例。页面只展示表格与摘要，不堆原始数据块。</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('片册厅')}>刷新片册</button>
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action" disabled={busy} onClick={exportSummary}>导出片况摘要</button>
              <button className="action accent" disabled={busy} onClick={() => setTab('验收档')}>去验收档</button>
            </div>
            <div className="scroll">
              <table>
                <thead><tr><th>编号</th><th>片名</th><th>时钟极性</th><th>采样相位</th><th>位宽</th><th>寄存器格</th><th>说明</th></tr></thead>
                <tbody>
                  {(catalog?.实例 || []).map((p) => (
                    <tr key={p.编号}><td>{p.编号}</td><td>{p.片名}</td><td>{p.时钟极性}</td><td>{p.采样相位}</td><td>{p.位宽}</td><td>{p.寄存器格}</td><td>{p.说明}</td></tr>
                  ))}
                  {!catalog?.实例?.length && <tr><td colSpan={7} className="muted">暂无实例。</td></tr>}
                </tbody>
              </table>
            </div>
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}

        {tab === '验收档' && (
          <section className="panel acceptance-panel">
            <h2>验收档 · 红态留证与双路径同轮核验</h2>
            <p className="lead">
              一键执行契约全流程：旧快照复现读回错位红态 → 修复栈绿轮（身份 A5 / 版本 31 交错读齐）
              → 综合零锁存 → 十二试炼 → 两个负例守卫 → 甲/乙两条路径 → 红/绿证据与报告落盘，时刻不叠。
            </p>
            <div className="toolbar">
              <button className="action accent" disabled={busy} onClick={runAcceptance}>
                {busy ? '验收执行中…' : '执行整轮验收（留红/绿证据）'}
              </button>
              <button className="action" disabled={busy} onClick={runNegative}>跑两个负例</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('验收档')}>刷新证据</button>
            </div>

            {acceptance && (
              <div className={`verdict-banner ${acceptance.整轮通过 ? 'green' : 'red'}`}>
                <div className="verdict-main">
                  <span className="verdict-title">{acceptance.整轮通过 ? '整轮验收通过' : '整轮验收有红项'}</span>
                  <span className="muted">{acceptance.时刻} · 耗时 {acceptance.耗时毫秒}ms · 报告 {acceptance.时间戳}</span>
                </div>
                <div className="verdict-items">
                  {Object.entries(acceptance.总判定项 || {}).map(([k, v]) => (
                    <span key={k} className={`verdict-item ${v ? 'yes' : 'no'}`}><Check ok={v} />{k}</span>
                  ))}
                </div>
              </div>
            )}

            {acceptance && (
              <>
                <div className="section-title">运行灯计数（开轮 → 收口，三项都须上涨）</div>
                <div className="kv">
                  {[
                    ['仿真次数', acceptance.开轮计数?.仿真次数, acceptance.收口计数?.仿真次数, acceptance.计数增量?.仿真次数],
                    ['综合次数', acceptance.开轮计数?.综合次数, acceptance.收口计数?.综合次数, acceptance.计数增量?.综合次数],
                    ['试炼次数', acceptance.开轮计数?.试炼次数, acceptance.收口计数?.试炼次数, acceptance.计数增量?.试炼次数],
                    ['进程异常', acceptance.开轮计数?.进程异常, acceptance.收口计数?.进程异常, null],
                  ].map(([k, b, a, d]) => (
                    <div className="card" key={k}>
                      <div className="k">{k}</div>
                      <div className="v count-line">{b} → <b>{a}</b> {d != null && <span className={d > 0 ? 'ok-text' : 'bad-text'}>(+{d})</span>}</div>
                    </div>
                  ))}
                </div>

                <div className="section-title">两条验收路径 · 同轮可核</div>
                <div className="grid-2">
                  <PathCard title="路径甲 · 从仿真起手（仿真→线态板→对谈席→寄存墙→导出→综合）" path={acceptance.路径甲_仿真起手} />
                  <PathCard title="路径乙 · 从导出起手（导出→仿真→综合→线态板→对谈席）" path={acceptance.路径乙_导出起手} />
                </div>

                <div className="section-title">负例守卫（故意造红，闸门必须拦住）</div>
                <div className="grid-2">
                  <div className="neg-card">
                    <div className="path-head"><b>负例一 · 释放后串出仍翻却报安静</b>
                      <Badge ok={acceptance.负例?.负例一_释放后串出仍翻?.守护拦截}
                        text={acceptance.负例?.负例一_释放后串出仍翻?.守护拦截 ? '守卫判红·拦截' : '漏网'} /></div>
                    <p className="muted">{acceptance.负例?.负例一_释放后串出仍翻?.守卫判定}</p>
                    <div className="scroll mini"><table>
                      <thead><tr><th>轮次</th><th>核对点</th><th>翻转数</th><th>电平</th><th>pass</th></tr></thead>
                      <tbody>
                        {(acceptance.负例?.负例一_释放后串出仍翻?.RQUIET记录 || []).map((q, i) => (
                          <tr key={i}><td>{q.轮次}</td><td>{q.核对点}</td><td className="bad-text">{q.翻转数}</td><td>{q.电平}</td>
                            <td><Check ok={q.通过} /></td></tr>
                        ))}
                      </tbody>
                    </table></div>
                  </div>
                  <div className="neg-card">
                    <div className="path-head"><b>负例二 · 墙绿锁存红仍报过门</b>
                      <Badge ok={acceptance.负例?.负例二_墙绿锁存红?.守护拦截}
                        text={acceptance.负例?.负例二_墙绿锁存红?.守护拦截 ? '守卫判红·拦截' : '漏网'} /></div>
                    <p className="muted">{acceptance.负例?.负例二_墙绿锁存红?.守卫判定}</p>
                    <div className="kv compact">
                      <div className="card"><div className="k">锁存告警</div><div className="v bad-text">{acceptance.负例?.负例二_墙绿锁存红?.锁存综合?.锁存告警}</div></div>
                      <div className="card"><div className="k">$_DLATCH</div><div className="v mono bad-text">{acceptance.负例?.负例二_墙绿锁存红?.锁存综合?.DLATCH单元}</div></div>
                      <div className="card"><div className="k">组闸整门</div><div className="v">{acceptance.负例?.负例二_墙绿锁存红?.整门正确判红 ? <Badge ok={false} text="正确判红" /> : <Badge ok text="误放" />}</div></div>
                    </div>
                  </div>
                </div>
              </>
            )}

            {negResult && !acceptance && (
              <>
                <div className="section-title">即时负例运行结果</div>
                <pre className="export-box">{JSON.stringify(negResult, null, 2)}</pre>
              </>
            )}

            <div className="section-title">留存片况证据（红态错位 / 绿态读齐，导出时刻不叠）</div>
            <div className="ev-list">
              {evidence.map((item) => (
                <EvidenceCard key={item.文件 + item.时间戳} item={item} onOpenDoc={openDoc} />
              ))}
              {!evidence.length && <p className="muted">暂无证据，点击“执行整轮验收”生成红/绿片况。</p>}
            </div>

            {docView && (
              <div className="doc-view">
                <div className="doc-head">
                  <b>文书查看：{docView.path}</b>
                  <button className="action secondary tiny" onClick={() => setDocView(null)}>关闭</button>
                </div>
                <pre className="export-box doc-pre">{docView.text}</pre>
              </div>
            )}
          </section>
        )}

        {tab === '线态板' && (
          <section className="panel">
            <h2>线态板</h2>
            <p className="lead">片选、时钟、串入串出与忙灯末态；下方为采样窗内主端装配出的整字节列（与对谈席同轮）。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('线态板')}>刷新线态</button>
            </div>
            <RoundBar rnd={lines} />
            <div className="wire-board">
              <div className="wire"><div className="name">片选</div><div className="val">{lines?.片选 ?? '-'}</div></div>
              <div className="wire"><div className="name">时钟</div><div className="val">{lines?.时钟 ?? '-'}</div></div>
              <div className="wire"><div className="name">串入</div><div className="val">{lines?.串入 ?? '-'}</div></div>
              <div className="wire"><div className="name">串出（末态）</div><div className="val">{lines?.串出 ?? '-'}</div></div>
              <div className="wire"><div className="name">忙灯</div><div className="val">{lines?.忙 ?? '-'}</div></div>
            </div>
            <div className="section-title">采样窗整字节列（RBREC 同源）</div>
            <div className="scroll">
              <table>
                <thead><tr><th>读段</th><th>模式</th><th>寄存器</th><th>地址</th><th>主端采到</th><th>墙面</th><th>核对</th></tr></thead>
                <tbody>
                  {(lines?.线态采样列 || []).map((c, i) => (
                    <tr key={i}><td>{c.读段}</td><td>{c.时序档}</td><td>{c.寄存器}</td><td className="mono">{c.地址}</td>
                      <td className="mono"><b>{c.主端采到整字节}</b></td><td className="mono">{c.墙面值}</td><td><Check ok={c.通过} /></td></tr>
                  ))}
                  {!lines?.线态采样列?.length && <tr><td colSpan={7} className="muted">尚无严格读回记录，先跑仿真。</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="section-title">片选释放安静</div>
            <div className="ev-four">
              {(lines?.释放安静 || []).map((q, i) => (
                <span key={i} className="four-chip">
                  {q.读段}·{q.核对点}：翻转 {q.翻转数} / 电平 {q.电平} <Check ok={q.通过} />
                </span>
              ))}
            </div>
            <p className="lead" style={{ marginTop: '1rem' }}>
              仿真 {lines?.仿真通过 ? <Badge ok text="通过" /> : <Badge ok={false} text="未过或未跑" />}
            </p>
          </section>
        )}

        {tab === '寄存墙' && (
          <section className="panel">
            <h2>寄存墙</h2>
            <p className="lead">八格寄存器末值。身份与版本只读；墙值必须与主端整字节读回同轮相等，禁止只看墙面报读通。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('寄存墙')}>刷新寄存</button>
            </div>
            <RoundBar rnd={{ 轮次id: regs?.轮次id, 身份: regs?.同轮核对?.身份, 版本: regs?.同轮核对?.版本, 同轮一致: (regs?.同轮核对?.身份?.通过 && regs?.同轮核对?.版本?.通过) }} />
            <div className="kv">
              {[
                ['身份', regs?.身份, 'A5', regs?.同轮核对?.身份],
                ['状态', regs?.状态, null, null],
                ['控制', regs?.控制, null, null],
                ['数据', regs?.数据, null, null],
                ['计数', regs?.计数, null, null],
                ['标志', regs?.标志, null, null],
                ['影子', regs?.影子, null, null],
                ['版本', regs?.版本, '31', regs?.同轮核对?.版本],
              ].map(([k, v, exp, cmp]) => (
                <div className="card" key={k}>
                  <div className="k">{k}{exp && <span className="muted">（固定 {exp}）</span>}</div>
                  <div className={`v mono ${exp && v === exp ? 'ok-text' : ''}`}>{v ?? '-'}</div>
                  {cmp && <div className="cmp-line">主端读回 <b className="mono">{cmp.主端读回}</b> <Check ok={cmp.通过} /></div>}
                </div>
              ))}
            </div>
            <div className="scroll" style={{ marginTop: '1rem' }}>
              <table>
                <thead><tr><th>址</th><th>名</th><th>可写</th><th>说明</th></tr></thead>
                <tbody>
                  {(regs?.册 || catalog?.寄存器 || []).map((r) => (
                    <tr key={r.址}><td>{r.址}</td><td>{r.名}</td><td>{r.可写}</td><td>{r.说明}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '对谈席' && (
          <section className="panel">
            <h2>对谈席</h2>
            <p className="lead">主端逐笔整字节读回（RBREC）与读段收口（RBSEG）。身份与版本交错出现，同一轮两笔皆过才收口。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('对谈席')}>刷新对谈</button>
            </div>
            <RoundBar rnd={dialog} />
            <div className="kv">
              <div className="card"><div className="k">节拍行数</div><div className="v">{dialog?.节拍行数 ?? (wave?.节拍 || []).length}</div></div>
              <div className="card"><div className="k">RBREC 笔数</div><div className="v">{dialog?.读回?.length ?? 0}</div></div>
              <div className="card"><div className="k">严格核对</div>
                <div className="v">{dialog?.严格核对?.严格核对通过 ? <Badge ok text="全过" /> : <Badge ok={false} text="有失败" />}</div></div>
              <div className="card"><div className="k">仿真</div><div className="v">{dialog?.仿真通过 ? '通过' : '未过'}</div></div>
            </div>
            <div className="section-title">读段收口（身份/版本同轮两笔）</div>
            <div className="ev-four">
              {(dialog?.读段收口 || []).map((s) => (
                <span key={s.读段} className={`four-chip ${s.收口 ? 'pass-chip' : 'fail-chip'}`}>
                  {s.读段} · mode={s.时序档} · id={s.身份} ver={s.版本} <Check ok={s.收口} />
                </span>
              ))}
            </div>
            <div className="section-title">逐笔读回整字节</div>
            <div className="scroll">
              <table>
                <thead><tr><th>轮次</th><th>读段</th><th>模式</th><th>地址</th><th>寄存器</th><th>墙面值</th><th>主端读回</th><th>期望</th><th>结果</th></tr></thead>
                <tbody>
                  {(dialog?.读回 || []).map((r, i) => (
                    <tr key={i} className={r.通过 ? '' : 'row-bad'}>
                      <td className="mono">{r.轮次}</td><td>{r.读段}</td><td>{r.时序档}</td>
                      <td className="mono">{r.地址}</td><td>{r.寄存器名}</td>
                      <td className="mono">{r.墙面值}</td><td className="mono"><b>{r.主端读回}</b></td>
                      <td className="mono">{r.期望值}</td><td><Check ok={r.通过} /></td>
                    </tr>
                  ))}
                  {!dialog?.读回?.length && <tr><td colSpan={9} className="muted">尚无 RBREC 记录，先跑仿真。</td></tr>}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '节拍卷' && (
          <section className="panel">
            <h2>节拍卷</h2>
            <p className="lead">仿真节拍表（ROW）。可纵览片选与寄存器随拍变化。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('节拍卷')}>刷新节拍</button>
            </div>
            <div className="scroll">
              <table>
                <thead><tr><th>节拍</th><th>时序档</th><th>片选</th><th>时钟</th><th>串入</th><th>串出</th><th>忙</th><th>身份</th><th>数据</th><th>标志</th><th>计数</th></tr></thead>
                <tbody>
                  {(wave?.节拍 || []).slice(-80).map((r) => (
                    <tr key={r.节拍}><td>{r.节拍}</td><td>{r.时序档}</td><td>{r.片选}</td><td>{r.时钟}</td><td>{r.串入}</td><td>{r.串出}</td><td>{r.忙}</td><td>{r.身份}</td><td>{r.数据}</td><td>{r.标志}</td><td>{r.计数}</td></tr>
                  ))}
                  {!wave?.节拍?.length && <tr><td colSpan={11} className="muted">尚无节拍，先跑仿真。</td></tr>}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '综合闸' && (
          <section className="panel">
            <h2>综合闸</h2>
            <p className="lead">进程异常、仿真对拍、锁存告警、耗时门闩与“同拍同值”六门；任一反相整门红。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSynth}>跑综合</button>
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('综合闸')}>刷新门闩</button>
            </div>
            <div className="kv gates-grid">
              {Object.entries(limits || {}).map(([name, g]) => (
                <div className={`card gate-card ${g.通过 ? 'gate-ok' : 'gate-bad'}`} key={name}>
                  <div className="k">{name} {g.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}</div>
                  <div className="v" style={{ fontSize: '0.92rem', fontWeight: 500 }}>
                    {g.说明}
                    {g.实际毫秒 != null ? ` · ${g.实际毫秒} ms（上限 ${g.上限毫秒}）` : ''}
                    {g.实际 != null && g.实际毫秒 == null ? ` · 实际 ${g.实际}` : ''}
                  </div>
                  {Array.isArray(g.明细) && (
                    <ul className="gate-detail">
                      {g.明细.map((c, i) => (
                        <li key={i} className={c.通过 ? 'yes' : 'no'}><Check ok={c.通过} />{c.面}·{c.项}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
              {!limits && <p className="muted">尚未拉取门闩。</p>}
            </div>
          </section>
        )}

        {tab === '试炼单' && (
          <section className="panel">
            <h2>试炼单</h2>
            <p className="lead">
              内置十二项试炼。B01 身份读回、B10 版本读回以主端 RBREC 整字节为准（非墙面自报）；
              B12 以 RQUIET 安静+忙灯收口为准；B08 为整包仿真收口。
              {drillBatchTime && <span className="muted">　最近批次 {drillBatchTime}（已持久化）</span>}
            </p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runAllDrills}>跑全部试炼</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('试炼单')}>刷新列表与持久结果</button>
            </div>
            <div className="four-required">
              {REQUIRED_DRILLS.map((c) => {
                const row = drillRows.find((x) => x.编号 === c)
                return (
                  <span key={c} className={`four-chip big ${row?.核对通过 ? 'pass-chip' : row ? 'fail-chip' : ''}`}>
                    {c} {DRILL_TITLES[c]}
                    {row ? <Badge ok={row.核对通过} text={row.核对通过 ? '通过勾' : '未过'} /> : <span className="muted">未跑</span>}
                  </span>
                )
              })}
            </div>
            <div className="scroll">
              <table>
                <thead><tr><th>编号</th><th>标题</th><th>说明</th><th>期望</th><th>结果</th><th>核对依据</th><th></th></tr></thead>
                <tbody>
                  {drills.map((d) => {
                    const hit = drillRows.find((x) => x.编号 === d.编号)
                    return (
                      <tr key={d.编号}>
                        <td>{d.编号}</td><td>{d.标题}</td><td>{d.说明}</td><td>{d.期望}</td>
                        <td>{hit ? <Badge ok={hit.核对通过} text={hit.核对通过 ? '通过' : '未过'} /> : <span className="muted">未跑</span>}</td>
                        <td className="muted" style={{ fontSize: '0.8rem' }}>{hit?.核对依据 || ''}</td>
                        <td><button className="action secondary" disabled={busy} onClick={() => runDrill(d.编号)}>跑试炼</button></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '运行灯' && (
          <section className="panel">
            <h2>运行灯</h2>
            <p className="lead">{status?.说明 || '服务计数与工具就绪。'}</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('运行灯')}>刷新运行灯</button>
              <button className="action" disabled={busy} onClick={exportSummary}>导出片况摘要</button>
              <button className="action accent" disabled={busy} onClick={() => setTab('验收档')}>查看验收证据</button>
            </div>
            <div className="kv">
              <div className="card"><div className="k">仿真次数</div><div className="v">{status?.仿真次数 ?? 0}</div></div>
              <div className="card"><div className="k">综合次数</div><div className="v">{status?.综合次数 ?? 0}</div></div>
              <div className="card"><div className="k">试炼次数</div><div className="v">{status?.试炼次数 ?? 0}</div></div>
              <div className="card"><div className="k">进程异常</div><div className={`v ${status?.进程异常 ? 'bad-text' : 'ok-text'}`}>{status?.进程异常 ?? 0}</div></div>
              <div className="card"><div className="k">证据份数</div><div className="v">{status?.证据份数 ?? 0}</div></div>
              <div className="card"><div className="k">最近验收</div>
                <div className="v">{status?.最近验收?.整轮通过 === true ? <Badge ok text="整轮绿" /> : status?.最近验收?.整轮通过 === false ? <Badge ok={false} text="有红项" /> : <span className="muted">未验收</span>}</div>
                <div className="muted" style={{ fontSize: '0.75rem' }}>{status?.最近验收?.时刻 || ''}</div>
              </div>
            </div>
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}
      </main>
    </div>
  )
}
