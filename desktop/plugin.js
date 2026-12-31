import { host, useValue, useQuery, Button, Input, ROUTES_AREA, SIDEBAR_NAV_AREA, PALETTE_AREA, COMPOSER_AREAS } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx as h, Fragment } from 'react/jsx-runtime'

const ID = 'workflows'
const PATH = '/workflows'
const KIND_LABELS = {
  code: { implement: 'Implement', test: 'Run tests', review: 'Review' },
  media: { implement: 'Create', test: 'Check files', review: 'Look and judge' }
}
const KINDS = ['implement', 'test', 'review']
const NOTES_MAX = 4000            // the server keeps this many characters of a step's instructions
const NOTES_HINT = {
  code: { implement: 'e.g. Follow the design in docs/plan.md. Do not change the login page.',
    test: 'e.g. Also open the site at phone width and check the menu.', review: 'e.g. Pay most attention to how payments are handled.' },
  media: { implement: 'e.g. Make two options of each picture, in warm evening light.',
    test: 'e.g. Every picture must be at least 1920 pixels wide.', review: 'e.g. Check that hands, faces and any lettering look right.' }
}
const kindLabel = (mode, k) => (KIND_LABELS[mode] || KIND_LABELS.code)[k] || k
const STATUS = {
  running: 'Running', paused: 'Paused', 'needs-you': 'Needs you', done: 'Done', stopped: 'Stopped',
  ready: 'Waiting', failed: 'Could not run', skipped: 'Skipped', held: 'Saved for the final check', approval: 'Needs your approval'
}
const uid = () => 's-' + Math.random().toString(36).slice(2, 10)
const NOTE_TEXT = { retrying: 'delivery failed, retrying', uncertain: 'delivery timed out; it may still arrive', abandoned: 'could not be delivered' }

const css = `.wf2{padding:24px;max-width:1200px;margin:auto;color:var(--ui-text-primary);font:14px/1.5 inherit}
.wf2 *{box-sizing:border-box}.wf2 h1{font-size:26px;margin:0}.wf2 h2{font-size:17px;margin:0 0 10px}.wf2 h3{font-size:15px;margin:0}
.wf2 p{margin:4px 0 10px;color:var(--ui-text-secondary)}.wf2 .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.wf2 .spread{justify-content:space-between}.wf2 .card{border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:14px;margin:0 0 10px;background:var(--ui-bg-secondary)}
.wf2 .grid{display:grid;grid-template-columns:minmax(240px,1fr) minmax(0,2.4fr);gap:18px;margin-top:16px}
.wf2 select,.wf2 textarea,.wf2 input[type=number]{min-height:36px;border:1px solid var(--ui-stroke-secondary);border-radius:6px;padding:6px 8px;background:var(--ui-bg-primary);color:var(--ui-text-primary);font:inherit;max-width:100%}
.wf2 textarea{width:100%;min-height:90px}.wf2 label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--ui-text-secondary)}
.wf2 .pill{font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid var(--ui-stroke-secondary);color:var(--ui-text-secondary);white-space:nowrap}
.wf2 .pill.running{border-color:var(--ui-accent);color:var(--ui-accent)}.wf2 .pill.needs-you,.wf2 .pill.failed,.wf2 .pill.approval{border-color:#d97706;color:#d97706}
.wf2 .pill.done{border-color:#16a34a;color:#16a34a}.wf2 .sel{border-color:var(--ui-accent)}.wf2 .list button{width:100%;text-align:left}
.wf2 .steprow{display:grid;grid-template-columns:130px minmax(0,1fr) 110px auto;gap:8px;align-items:center;margin:6px 0}
.wf2 .step{padding:8px 0;border-bottom:1px solid var(--ui-stroke-secondary)}.wf2 .step .steprow{margin:0 0 6px}
.wf2 .step textarea{min-height:38px;max-height:320px;field-sizing:content;resize:vertical}.wf2 li details{margin:2px 0 6px}
.wf2 .exec{border-left:3px solid var(--ui-stroke-secondary);padding:6px 0 10px 12px;margin-left:4px}.wf2 .exec.running{border-color:var(--ui-accent)}
.wf2 .exec.done{border-color:#16a34a}.wf2 .exec.failed,.wf2 .exec.bad{border-color:#d97706}.wf2 pre{white-space:pre-wrap;max-height:260px;overflow:auto;font-size:12px}
.wf2 .notice{border-left:3px solid var(--ui-accent);padding:10px 14px;background:var(--ui-bg-secondary);margin:12px 0}
.wf2 .health{margin:16px 0 0;padding:10px 14px}.wf2 .health ul{margin:6px 0 0;padding-left:22px}
.wf2 .health.ok{border-color:#16a34a}.wf2 .health.attention{border-color:#d97706}.wf2 .health.problem{border-color:#dc2626}
.wf2 .health .err{color:#dc2626}.wf2 .dot{width:12px;height:12px;border-radius:50%;display:inline-block;flex:none}
.wf2 .link{background:none;border:0;padding:0;color:var(--ui-accent);cursor:pointer;font:inherit;text-decoration:underline}
.wf2 .err{color:#d97706}.wf2 .muted{color:var(--ui-text-secondary);font-size:12px}
.wf2 select option,.wf2 select optgroup{background-color:var(--ui-bg-elevated,var(--ui-bg-primary));color:var(--ui-text-primary)}
@media(max-width:760px){.wf2{padding:14px}.wf2 .grid{grid-template-columns:1fr}.wf2 .steprow{grid-template-columns:1fr}}`

const btn = (text, onClick, props = {}) => h(Button, { type: 'button', onClick, size: 'sm', ...props, children: text })
const pill = s => h('span', { className: 'pill ' + s, children: STATUS[s] || s })
const errText = e => String((e && (e.detail || e.message)) || 'Request failed').replace(/^HTTP \d+:?\s*/, '')
const ago = t => { const s = Math.round(Date.now() / 1000 - t); return s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago` }

function WhoSelect({ value, options, onChange, label, kind }) {
  const groups = {}
  // The script can only run tests.
  for (const o of options.filter(o => o.id !== 'script' || kind === 'test')) (groups[o.group] = groups[o.group] || []).push(o)
  const known = options.some(o => o.id === value)
  return h('select', {
    'aria-label': label || 'Who does it', value, onChange: e => onChange(e.target.value),
    children: [
      !known && value ? h('option', { value, children: value }, 'cur') : null,
      ...Object.entries(groups).map(([g, os]) => h('optgroup', { label: g, children: os.map(o => h('option', { value: o.id, disabled: !o.id, children: o.label }, o.id || o.label)) }, g))
    ]
  })
}

function labelFor(who, options) {
  const o = options.find(x => x.id === who)
  return o ? (o.group && o.group !== 'Claude Code' && o.group !== 'Hermes' ? `${o.label} · ${o.group}` : o.label) : who
}

// What the owner wants the agent doing this step to know. Sent with the task each time the step runs.
function StepInstructions({ step, mode, title, onChange }) {
  const v = step.notes || ''
  return h('div', { children: [
    h('label', { children: ['Step instructions (optional)', h('textarea', { rows: v ? 5 : 1, value: v, maxLength: NOTES_MAX, 'aria-label': `Step instructions for ${title}`,
      placeholder: step.who === 'script' ? 'The test command. Leave empty to find it in the project.' : (NOTES_HINT[mode] || NOTES_HINT.code)[step.kind], onChange: e => onChange(e.target.value) })] }),
    v ? h('div', { className: 'row spread', style: { marginTop: 4 }, children: [
      h('span', { className: 'muted', children: (step.kind === 'implement' ? 'Whoever makes the fixes follows these too. ' : '') + `${v.length.toLocaleString()} of ${NOTES_MAX.toLocaleString()} characters` }),
      btn('Clear', () => onChange(''), { variant: 'ghost', 'aria-label': `Clear the instructions for ${title}` })] }) : null
  ] })
}

function Editor({ ctx, initial, options, templates, onDone }) {
  const [t, setT] = useState(() => ({ mode: 'code', approve: false, next: '', mac_render: false, ...JSON.parse(JSON.stringify(initial)) }))
  const mode = t.mode || 'code'
  // Switching type relabels steps that still carry the old type's default names.
  const setMode = m => setT({ ...t, mode: m, mac_render: m === 'media' ? t.mac_render : false,
    steps: t.steps.map(s => s.title === kindLabel(mode, s.kind) ? { ...s, title: kindLabel(m, s.kind) } : s) })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (i, patch) => setT({ ...t, steps: t.steps.map((s, j) => j === i ? { ...s, ...patch } : s) })
  const move = (i, d) => { const st = [...t.steps];[st[i], st[i + d]] = [st[i + d], st[i]]; setT({ ...t, steps: st }) }
  async function save() {
    setBusy(true); setErr('')
    try {
      const body = { name: t.name, description: t.description, steps: t.steps.map(s => ({ ...s, notes: (s.notes || '').trim() })), fixer: t.fixer, max_rounds: Number(t.max_rounds),
        mode, approve: !!t.approve, next: t.approve ? (t.next || null) : null, mac_render: !!t.mac_render, part_of: t.part_of || null,
        quick: mode === 'code' && !!t.quick, review_minutes: Number(t.review_minutes) || 20 }
      if (t.id && !t.isNew) await ctx.rest('/templates/' + t.id, { method: 'PUT', body })
      else await ctx.rest('/templates', { method: 'POST', body })
      onDone(true)
    } catch (e) { setErr(errText(e)) } finally { setBusy(false) }
  }
  return h('div', {
    className: 'card', children: [
      h('div', { className: 'row spread', children: [h('h2', { children: t.isNew ? 'New workflow' : 'Edit workflow' }), btn('Cancel', () => onDone(false))] }),
      h('div', { className: 'row', children: [
        h('label', { style: { flex: 1 }, children: ['Name', h(Input, { value: t.name, onChange: e => setT({ ...t, name: e.target.value }) })] }),
      ] }),
      h('label', { children: ['What it is for (optional)', h(Input, { value: t.description || '', onChange: e => setT({ ...t, description: e.target.value }) })] }),
      h('div', { className: 'row', style: { marginTop: 10 }, children: [
        h('label', { children: ['Type', h('select', { value: mode, onChange: e => setMode(e.target.value), children: [
          h('option', { value: 'code', children: 'Software: build, test, review' }, 'code'),
          h('option', { value: 'media', children: 'Pictures & video: create, check, judge' }, 'media')] })] }),
        mode === 'media' ? h('label', { style: { flexDirection: 'row', alignItems: 'center' }, children: [
          h('input', { type: 'checkbox', checked: !!t.mac_render, onChange: e => setT({ ...t, mac_render: e.target.checked }) }),
          'Renders on the local model server (its other steps wait while it renders)'] }) : null
      ] }),
      h('div', { className: 'row', style: { marginTop: 6 }, children: [
        h('label', { style: { flexDirection: 'row', alignItems: 'center' }, children: [
          h('input', { type: 'checkbox', checked: !!t.approve, onChange: e => setT({ ...t, approve: e.target.checked }) }),
          'Pause for my approval when the reviews pass'] }),
        t.approve ? h('label', { children: ['Then continue with', h('select', { value: t.next || '', onChange: e => setT({ ...t, next: e.target.value }), children: [
          h('option', { value: '', children: 'Nothing (approving finishes the run)' }, ''),
          ...((templates && templates.data) || []).filter(x => x.id !== t.id).map(x => h('option', { value: x.id, children: x.name }, x.id))] })] }) : null
      ] }),
      h('h3', { style: { marginTop: 14 }, children: 'Steps' }),
      h('p', { children: mode === 'media'
        ? 'Order is fixed: Create first, then the file checks side by side, then the reviewers side by side (saving sorts them that way). The reviewer looks at every picture or video frame; if a required check or review fails, the fixer re-renders what was flagged and they run again. Advice-only steps never block.'
        : 'Order is fixed: Implement first, then all test steps side by side, then all reviews side by side (saving sorts them that way). If a required test fails or a required review asks for changes, the fixer corrects it and the tests and reviews run again. Advice-only steps never block.' }),
      ...t.steps.map((s, i) => h('div', { className: 'step', children: [h('div', { className: 'steprow', children: [
        h('select', { 'aria-label': 'What', value: s.kind, onChange: e => set(i, { kind: e.target.value, title: kindLabel(mode, e.target.value), who: s.who === 'script' && e.target.value !== 'test' ? 'profile-default' : s.who }), children: KINDS.map(k => h('option', { value: k, children: kindLabel(mode, k) }, k)) }),
        h(WhoSelect, { value: s.who, options, kind: mode === 'code' ? s.kind : '', onChange: v => set(i, { who: v }) }),
        s.kind === 'implement' ? h('span', { className: 'muted', children: 'Always' }) :
          h('label', { style: { flexDirection: 'row', alignItems: 'center' }, children: [h('input', { type: 'checkbox', checked: !!s.required, onChange: e => set(i, { required: e.target.checked }) }), s.required ? 'Must pass' : 'Advice only'] }),
        h('div', { className: 'row', children: [btn('↑', () => move(i, -1), { disabled: i === 0, 'aria-label': 'Move up' }), btn('↓', () => move(i, 1), { disabled: i === t.steps.length - 1, 'aria-label': 'Move down' }), btn('Remove', () => setT({ ...t, steps: t.steps.filter((_, j) => j !== i) }), { disabled: t.steps.length === 1 })] })
      ] }), h(StepInstructions, { step: s, mode, title: s.title || kindLabel(mode, s.kind), onChange: v => set(i, { notes: v }) })] }, s.id)),
      h('div', { className: 'row', style: { marginTop: 10 }, children: [
        btn('+ ' + kindLabel(mode, 'review'), () => setT({ ...t, steps: [...t.steps, { id: uid(), kind: 'review', who: 'claude-code', required: true, title: kindLabel(mode, 'review'), notes: '' }] })),
        btn('+ ' + kindLabel(mode, 'test'), () => setT({ ...t, steps: [...t.steps, { id: uid(), kind: 'test', who: t.fixer || 'profile-default', required: true, title: kindLabel(mode, 'test'), notes: '' }] })),
        t.steps.some(s => s.kind === 'implement') ? null : btn('+ ' + kindLabel(mode, 'implement'), () => setT({ ...t, steps: [{ id: uid(), kind: 'implement', who: 'profile-default', required: true, title: kindLabel(mode, 'implement'), notes: '' }, ...t.steps] }))
      ] }),
      h('div', { className: 'row', style: { marginTop: 12 }, children: [
        h('label', { children: ['Fixes are made by', h(WhoSelect, { value: t.fixer, options, onChange: v => setT({ ...t, fixer: v }), label: 'Fixer' })] }),
        h('label', { children: ['Fix rounds before it stops and asks you', h('input', { type: 'number', min: 0, max: 5, value: t.max_rounds, onChange: e => setT({ ...t, max_rounds: e.target.value }) })] })
      ] }),
      mode === 'code' ? h('div', { className: 'row', style: { marginTop: 8 }, children: [
        h('label', { style: { flexDirection: 'row', alignItems: 'center' }, children: [
          h('input', { type: 'checkbox', checked: !!t.quick, onChange: e => setT({ ...t, quick: e.target.checked }) }),
          'Quick reviews: one full review with a time limit, then only the fixes are checked again'] }),
        t.quick ? h('label', { children: ['Minutes per review', h('input', { type: 'number', min: 5, max: 180, value: t.review_minutes || 20, onChange: e => setT({ ...t, review_minutes: e.target.value }) })] }) : null
      ] }) : null,
      err ? h('p', { className: 'err', role: 'alert', children: err }) : null,
      h('div', { className: 'row', style: { marginTop: 12 }, children: [btn(busy ? 'Saving…' : 'Save workflow', save, { disabled: busy || !t.name.trim() })] })
    ]
  })
}

function DefaultPicker({ ctx, templates, profile }) {
  const q = useQuery({ queryKey: [ID, 'settings', profile], queryFn: () => ctx.rest('/settings?chat_profile=' + encodeURIComponent(profile)), retry: false })
  const [err, setErr] = useState('')
  const cur = (q.data && q.data.default_workflow) || ''
  const save = async v => { setErr(''); try { await ctx.rest('/settings', { method: 'PUT', body: { chat_profile: profile, default_workflow: v || null } }); q.refetch() } catch (e) { setErr(errText(e)) } }
  return h('div', { className: 'card', children: [
    h('div', { className: 'row', children: [
      h('label', { children: [`Default workflow for the ${profile} profile`, h('select', { value: cur, onChange: e => save(e.target.value), children: [
        h('option', { value: '', children: 'None — only when I ask for one' }, ''),
        ...(templates.data || []).filter(t => !t.part_of).map(t => h('option', { value: t.id, children: t.name }, t.id))] })] })
    ] }),
    h('p', { className: 'muted', children: cur ? 'In this profile, when you ask a session to build or fix something, the agent hands it to this workflow and tells you. Say “don’t use a workflow” to skip it.' : 'Sessions use a workflow only when you pick one in the message box’s Workflow menu, or ask, e.g. “use Build & Review for this”.' }),
    err ? h('p', { className: 'err', children: err }) : null
  ] })
}

function Workflows({ ctx, templates, options, profile }) {
  const [editing, setEditing] = useState(null)
  const [err, setErr] = useState('')
  if (editing) return h(Editor, { ctx, initial: editing, options, templates, onDone: ok => { setEditing(null); if (ok) templates.refetch() } })
  const nameOf = id => ((templates.data || []).find(x => x.id === id) || {}).name || id
  return h('div', { children: [
    h('div', { className: 'row spread', children: [h('p', { children: 'Reusable recipes. Pick one when you start a run.' }),
      btn('New workflow', () => setEditing({ isNew: true, name: '', description: '', steps: [{ id: uid(), kind: 'implement', who: 'profile-default', required: true, title: 'Implement', notes: '' }], fixer: 'profile-default', max_rounds: 2 }), { variant: 'default' })] }),
    err ? h('p', { className: 'err', children: err }) : null,
    h(DefaultPicker, { ctx, templates, profile }),
    ...(templates.data || []).map(t => h('div', { className: 'card', children: [
      h('div', { className: 'row spread', children: [h('h3', { children: t.name }), h('div', { className: 'row', children: [
        t.mode === 'media' ? h('span', { className: 'pill', children: 'Pictures & video' }) : null,
        t.preset ? h('span', { className: 'pill', children: 'Preset' }) : null] })] }),
      t.description ? h('p', { children: t.description }) : null,
      h('ol', { style: { margin: '6px 0 8px 18px', padding: 0 }, children: t.steps.map(s => h('li', { children: [`${s.title || kindLabel(t.mode, s.kind)} — ${labelFor(s.who, options)}${s.kind !== 'implement' && !s.required ? ' (advice only)' : ''}`,
        s.notes ? h('details', { children: [h('summary', { className: 'muted', children: 'Step instructions' }), h('pre', { children: s.notes })] }) : null] }, s.id)) }),
      t.approve ? h('p', { className: 'muted', children: t.next ? `Pauses for your approval, then continues with ${nameOf(t.next)}.` : 'Pauses for your approval before it finishes.' }) : null,
      t.part_of ? h('p', { className: 'muted', children: `Starts by itself when you approve ${nameOf(t.part_of)}.` }) : null,
      h('p', { className: 'muted', children: `Fixes by ${labelFor(t.fixer, options)} · up to ${t.max_rounds} fix round${t.max_rounds === 1 ? '' : 's'}${t.quick ? ` · ${t.review_minutes || 20} minutes per review, then only the fixes` : ''}` }),
      h('div', { className: 'row', children: [
        btn('Edit', () => setEditing(t)),
        btn('Duplicate', () => setEditing({ ...JSON.parse(JSON.stringify(t)), isNew: true, id: undefined, name: t.name + ' (copy)' })),
        t.preset ? null : btn('Delete', async () => { try { await ctx.rest('/templates/' + t.id, { method: 'DELETE' }); templates.refetch() } catch (e) { setErr(errText(e)) } })
      ] })
    ] }, t.id))
  ] })
}

function Approval({ act }) {
  const [notes, setNotes] = useState('')
  return h('div', { className: 'notice', children: [
    h('strong', { children: 'Ready for your approval' }),
    h('p', { children: 'Look at the files (listed below, and shown in the session it came from). Write your picks, e.g. “k1 option 2, k2 option 1”, or what to change.' }),
    h('textarea', { 'aria-label': 'Your picks or changes', value: notes, onChange: e => setNotes(e.target.value) }),
    h('div', { className: 'row', style: { marginTop: 8 }, children: [
      btn('Approve', () => act('/approve', { decision: 'approve', notes }), { variant: 'default' }),
      btn('Ask for changes', () => act('/approve', { decision: 'changes', notes }), { disabled: !notes.trim() })
    ] })
  ] })
}

function RunDetail({ ctx, runId, options, profile, onSelect }) {
  const q = useQuery({ queryKey: [ID, 'run', runId], queryFn: () => ctx.rest('/runs/' + runId), refetchInterval: 3000, retry: false })
  const [err, setErr] = useState('')
  const [swap, setSwap] = useState({})
  const [lost, setLost] = useState(null)        // { exId, who }: Retry refused because a render was lost
  const r = q.data
  if (!r) return h('p', { children: q.error ? errText(q.error) : 'Loading…' })
  const act = async (path, body) => { setErr(''); try { await ctx.rest('/runs/' + runId + path, { method: 'POST', body: body || {} }); q.refetch() } catch (e) { setErr(errText(e)) } }
  // The chat a run came from is in the run's profile; its hidden step sessions are in the step profile.
  const open = (sid, prof) => host.openSession(sid, { profile: prof || r.profile, awaitHydration: false }).catch(e => setErr(errText(e)))
  const rounds = [...new Set(r.executions.map(e => e.round))]
  return h('div', { children: [
    h('div', { className: 'row spread', children: [h('h2', { children: r.card ? `${r.card.title} — ${r.name}` : r.session_title ? `${r.session_title} — ${r.name}` : r.name }), pill(r.awaiting === 'approval' && r.status === 'needs-you' ? 'approval' : r.status)] }),
    h('p', { style: { whiteSpace: 'pre-wrap' }, children: r.task.length > 1200 ? r.task.slice(0, 1200) + '…' : r.task }),
    r.parent_run ? h('div', { className: 'row', children: [h('span', { className: 'muted', children: 'Second part of an approved run.' }), onSelect ? btn('Open part 1', () => onSelect(r.parent_run)) : null] }) : null,
    r.next_run ? h('div', { className: 'row', children: [h('span', { className: 'muted', children: 'Approved; continued in a new run.' }), onSelect ? btn('Open the next part', () => onSelect(r.next_run)) : null] }) : null,
    h('p', { className: 'muted', children: `${r.workspace || 'No workspace folder'} · profile ${r.profile} · started ${ago(r.created_at)}${r.phase ? ` · now: ${r.phase}, round ${r.round}` : ''}` }),
    h('div', { className: 'row', children: [
      r.status === 'running' ? btn('Pause', () => act('/pause')) : null,
      ['paused', 'needs-you'].includes(r.status) && r.awaiting !== 'approval' ? btn('Resume', () => act('/resume')) : null,
      !['done', 'stopped'].includes(r.status) ? btn('Stop', () => act('/stop')) : null,
      r.card ? btn(`Open Kanban (board ${r.card.board})`, () => host.navigate('/kanban')) : null,
      r.origin_session ? btn('Open the session it came from', () => open(r.origin_session)) : null
    ] }),
    err ? h('p', { className: 'err', role: 'alert', children: err }) : null,
    r.awaiting === 'approval' && r.status === 'needs-you' ? h(Approval, { act }) : null,
    r.deliverables && r.deliverables.length ? h('details', { open: r.awaiting === 'approval', children: [
      h('summary', { children: `Files (${r.deliverables.length})` }),
      h('ul', { children: r.deliverables.map(p => h('li', { className: 'muted', style: { wordBreak: 'break-all' }, children: p }, p)) }),
      h('p', { className: 'muted', children: r.workspace ? `Output folder: ${r.workspace}` : '' })
    ] }) : null,
    r.score ? h('div', { children: [
      h('h3', { style: { marginTop: 14 }, children: `Finish line: ${r.score.items.filter(i => i.state === 'pass').length} of ${r.score.items.length} done${r.score.round === r.round ? '' : ' (last finished review)'}` }),
      h('ul', { children: r.score.items.map(i => h('li', { className: i.state === 'fail' ? 'err' : i.state === 'open' ? 'muted' : '', children: `${{ pass: 'Done', fail: 'Not done', open: 'Not confirmed' }[i.state]}: ${i.item}${i.why ? ` — ${i.why.slice(0, 300)}` : ''}` }, i.n)) })
    ] }) : null,
    r.acceptance ? h('p', { className: r.acceptance.decision === 'accepted' ? 'muted' : 'err', children: `Chat's acceptance: ${r.acceptance.decision === 'accepted' ? 'ACCEPTED' : 'NOT ACCEPTED'}${r.acceptance.slice ? ` (${r.acceptance.slice})` : ''} — ${r.acceptance.reasons.slice(0, 600)}` }) : null,
    !r.acceptance && r.accept_turn && r.status === 'done' ? h('p', { className: 'muted', children: 'Waiting for the chat’s own acceptance check.' }) : null,
    r.chain_from || r.chained_to ? h('div', { className: 'row', children: [
      r.chain_from && onSelect ? btn('Previous run (accepted)', () => onSelect(r.chain_from)) : null,
      r.chained_to && onSelect ? btn('Next run (started after acceptance)', () => onSelect(r.chained_to)) : null,
      r.slice ? h('span', { className: 'muted', children: `Slice: ${r.slice}` }) : null
    ] }) : null,
    NOTE_TEXT[r.note_status] ? h('p', { className: 'muted', children: `Note to the session it came from: ${NOTE_TEXT[r.note_status]}${r.notify_error ? ` (${r.notify_error.slice(0, 160)})` : ''}` }) : null,
    ...rounds.map(n => h(Fragment, { children: [
      h('h3', { style: { marginTop: 14 }, children: n === 0 ? 'First pass' : `Fix round ${n}` }),
      ...r.executions.filter(e => e.round === n).map(e => {
        const bad = ['FAIL', 'CHANGES_REQUIRED', 'BLOCKED'].includes(e.verdict)
        return h('div', { className: `exec ${e.status} ${bad ? 'bad' : ''}`, children: [
          h('div', { className: 'row spread', children: [
            h('strong', { children: `${e.title} — ${labelFor(e.who, options)}${e.kind !== 'implement' && e.kind !== 'fix' && !e.required ? ' (advice only)' : ''}` }),
            h('div', { className: 'row', children: [e.verdict ? h('span', { className: 'pill ' + (bad ? 'failed' : e.verdict === 'NOT RUN' ? '' : 'done'), children: e.verdict.replace('_', ' ').toLowerCase() }) : null, pill(e.status)] })
          ] }),
          e.status === 'ready' && e.waiting_for ? h('p', { className: 'muted', children: e.waiting_for[0].toUpperCase() + e.waiting_for.slice(1) + '.' }) : null,
          e.error ? h('p', { className: 'err', children: e.error }) : null,
          lost && lost.exId === e.id ? h('p', { className: 'err', role: 'alert', children: lost.text }) : null,
          h('div', { className: 'row', children: [
            e.session_id ? btn('Open session', () => open(e.session_id, r.step_profile || r.profile)) : null,
            (e.status === 'failed' || (e.status === 'done' && bad)) && e.round === r.round && e.kind === r.phase && !['done', 'stopped'].includes(r.status) ? h(Fragment, { children: [
              h(WhoSelect, { value: swap[e.id] || e.who, options, kind: r.mode === 'media' ? '' : e.kind, onChange: v => setSwap({ ...swap, [e.id]: v }), label: 'Retry with' }),
              btn('Retry', async () => {
                setLost(null)
                try { await ctx.rest('/runs/' + runId + '/retry/' + e.id, { method: 'POST', body: { who: swap[e.id] || '' } }); q.refetch() }
                catch (x) { const t = errText(x); if (/LOST_RENDER/.test(t)) setLost({ exId: e.id, text: t.replace('LOST_RENDER: ', '') }); else setErr(t) }
              }),
              lost && lost.exId === e.id ? btn('I checked the renderer: retry anyway', () => { setLost(null); act('/retry/' + e.id, { who: swap[e.id] || '', confirm_lost_render: true }) }) : null
            ] }) : null
          ] }),
          e.output ? h('details', { children: [h('summary', { children: 'Result' }), h('pre', { children: e.output.slice(-6000) })] }) : null
        ] }, e.id)
      })
    ] }, 'r' + n)),
    !['done', 'stopped'].includes(r.status) ? h('details', { style: { marginTop: 14 }, children: [
      h('summary', { children: 'Change who does a step for the rest of this run' }),
      ...r.steps.map(s => h('div', { className: 'row', children: [
        h('span', { style: { minWidth: 160 }, children: s.title }),
        h(WhoSelect, { value: swap['step-' + s.id] || s.who, options, kind: r.mode === 'media' ? '' : s.kind, onChange: v => setSwap({ ...swap, ['step-' + s.id]: v }) }),
        btn('Apply', () => act('/assign', { step_id: s.id, who: swap['step-' + s.id] || s.who }))
      ] }, s.id)),
      h('div', { className: 'row', children: [
        h('span', { style: { minWidth: 160 }, children: 'Fixer' }),
        h(WhoSelect, { value: swap.fixer || r.fixer, options, onChange: v => setSwap({ ...swap, fixer: v }) }),
        btn('Apply', () => act('/assign', { step_id: 'fixer', who: swap.fixer || r.fixer }))
      ] })
    ] }) : null,
    h('details', { style: { marginTop: 10 }, children: [h('summary', { children: 'Activity' }),
      h('ul', { children: [...r.log].reverse().map((l, i) => h('li', { className: 'muted', children: `${new Date(l.at * 1000).toLocaleTimeString()} — ${l.text}` }, i)) })] })
  ] })
}

const HEALTH_DOT = { ok: '#16a34a', attention: '#d97706', problem: '#dc2626' }
function Health({ ctx, onSelect }) {
  const q = useQuery({ queryKey: [ID, 'health'], queryFn: () => ctx.rest('/health'), refetchInterval: 10000, retry: false })
  const d = q.data
  const level = q.error ? 'problem' : d ? d.level : null
  const headline = q.error ? 'Can’t reach the Workflows backend' : d ? d.headline : 'Checking…'
  return h('section', { className: 'card health ' + (level || ''), role: 'status', 'aria-live': 'polite', children: [
    h('div', { className: 'row', children: [
      h('span', { className: 'dot', style: { background: HEALTH_DOT[level] || 'var(--ui-stroke-secondary)' }, 'aria-hidden': true }),
      h('strong', { children: 'Status: ' + headline }),
      d ? h('span', { className: 'muted', children: `checked ${new Date(d.checked_at * 1000).toLocaleTimeString()}` }) : null
    ] }),
    q.error ? h('p', { className: 'muted', children: errText(q.error) }) : null,
    d && d.items.length ? h('ul', { children: d.items.map((i, n) => h('li', { className: i.level === 'problem' ? 'err' : 'muted', children: [
      i.text,
      i.run_id && onSelect ? h('button', { type: 'button', className: 'link', onClick: () => onSelect(i.run_id), children: ' Show run' }) : null
    ] }, n)) }) : null
  ] })
}

// ---- Kanban cards done by a workflow
const CARD_PREFIX = 'workflow-'
let cardNames = {}               // workflow id (lower case) -> name, for the badge on the Kanban board
const cardWorkflows = list => (list || []).filter(t => !t.part_of)   // a second part starts by itself
async function loadCardNames(ctx) {
  try { cardNames = Object.fromEntries((await ctx.rest('/templates')).map(t => [t.id.toLowerCase(), t.name])) } catch (e) { /* the id is shown instead */ }
}
function cardBadge(card) {
  const who = card.assignee || ''
  if (!who.startsWith(CARD_PREFIX)) return null
  const id = who.slice(CARD_PREFIX.length)
  const name = cardNames[id] || id
  return { label: name, tone: 'violet', tooltip: `Done by the workflow "${name}". See it on the Workflows page.` }
}

// The whole card is filled in here; from then on it lives on the Kanban board.
function NewCard({ ctx, templates, onDone }) {
  const over = useQuery({ queryKey: [ID, 'kanban'], queryFn: () => ctx.rest('/kanban'), staleTime: 10000, retry: false })
  const usable = cardWorkflows(templates.data)
  const [f, setF] = useState({ board: '', template_id: '', title: '', task: '', finish_line: '', leave_alone: '', folder: null, chat_profile: null, priority: 0, waits_on: [] })
  const [limits, setLimits] = useState(null)      // null: as saved for the board
  const [idea, setIdea] = useState('')
  const [drafter, setDrafter] = useState('profile-default')
  const [draft, setDraft] = useState(null)        // { id, status, error, draft, was }: the last "Prepare card"
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const boards = (over.data && over.data.boards) || []
  const board = boards.find(b => b.slug === f.board) || boards[0]
  const slug = board ? board.slug : ''
  const forProfile = f.chat_profile === null ? (board && board.profile) || 'default' : f.chat_profile
  const models = useQuery({ queryKey: [ID, 'models', forProfile], queryFn: () => ctx.rest('/models?chat_profile=' + encodeURIComponent(forProfile)), enabled: !!slug, staleTime: 60000, retry: false })
  const drafting = !!draft && draft.status === 'working'
  useEffect(() => {
    if (!drafting) return
    let live = true, misses = 0, timer = null
    const look = async () => {
      try {
        const d = await ctx.rest('/kanban/draft/' + draft.id)
        if (!live) return
        misses = 0
        if (d.status !== 'working') return take(d)
      } catch (e) { if (!live) return; if (++misses >= 5) return setDraft(old => ({ ...old, status: 'failed', error: errText(e) })) }
      timer = setTimeout(look, 2000)
    }
    timer = setTimeout(look, 2000)
    return () => { live = false; clearTimeout(timer) }
  }, [draft && draft.id, drafting])
  function take(d) {
    if (d.status === 'done') {
      setF(old => ({ ...old, title: d.draft.title, task: d.draft.task, finish_line: d.draft.done_when.join('\n'), leave_alone: d.draft.leave_alone.join('\n') }))
      setErr('')
    }
    setDraft(old => ({ ...old, ...d }))
  }
  const cards = useQuery({ queryKey: [ID, 'kanban-cards', slug], queryFn: () => ctx.rest('/kanban/cards?board=' + encodeURIComponent(slug)), enabled: !!slug, retry: false })
  const set = change => { setErr(''); setF(old => ({ ...old, ...change })) }
  if (over.error) return h('p', { className: 'err', children: errText(over.error) })
  if (!over.data) return h('p', { children: 'Loading…' })
  if (over.data.problem) return h('p', { className: 'err', children: `Kanban cards aren't available: ${over.data.problem}.` })
  if (!over.data.enabled) return h('p', { className: 'muted', children: 'Workflows on Kanban cards is turned off. Turn it on in Hermes Market, Plugins, Workflows, settings.' })
  const workflow = f.template_id || (usable[0] && usable[0].id) || ''
  const chosen = usable.find(t => t.id === workflow) || {}
  const media = (chosen.mode || 'code') === 'media'
  const folder = media ? f.folder || '' : f.folder === null ? (board && board.folder) || '' : f.folder
  const cardProfile = forProfile   // named as in the other requests: Hermes refuses a body `profile` for another profile
  const savedLimits = (board && board.limits) || ''
  const limitsChanged = limits !== null && limits.trim() !== savedLimits
  async function putLimits() {
    await ctx.rest('/kanban/limits', { method: 'PUT', body: { board: slug, limits } })
    await over.refetch()
    setLimits(null)
  }
  async function saveLimits() {
    setBusy(true); setErr('')
    try { await putLimits(); host.notify({ kind: 'info', message: 'Saved. Every card on this board follows these limits.' }) } catch (e) { setErr(errText(e)) } finally { setBusy(false) }
  }
  async function prepare() {
    setErr(''); setDraft({ id: '', status: 'starting', was: { title: f.title, task: f.task, finish_line: f.finish_line, leave_alone: f.leave_alone } })
    try {
      const d = await ctx.rest('/kanban/draft', { method: 'POST', body: { idea, board: slug, template_id: workflow, folder, chat_profile: cardProfile, who: drafter } })
      setDraft(old => ({ ...old, ...d }))
    } catch (e) { setDraft(old => ({ ...old, status: 'failed', error: errText(e) })) }
  }
  async function create() {
    setBusy(true); setErr('')
    try {
      if (limitsChanged) await putLimits()       // never start a card without the limits shown beside it
      const made = await ctx.rest('/kanban/cards', { method: 'POST', body: { ...f, board: slug, template_id: workflow, folder, chat_profile: cardProfile } })
      host.notify({ kind: 'info', message: made.status === 'todo' ? 'Card created. It starts when the cards it waits on are done.' : 'Card created. It starts by itself within a few seconds, or when the card before it is finished.' })
      onDone()
    } catch (e) { setErr(errText(e)) } finally { setBusy(false) }
  }
  const field = (label, control) => h('label', { style: { flex: '1 1 200px' }, children: [label, control] })
  const waiting = !!draft && (draft.status === 'starting' || draft.status === 'working')
  const made = draft && draft.status === 'done' ? draft.draft : null
  const hadText = draft && draft.was && Object.values(draft.was).some(v => v.trim())
  const pick = (label, value, options, onChange) => field(label, h('select', { value, disabled: waiting, onChange: e => onChange(e.target.value), children: options.map(([v, text]) => h('option', { value: v, children: text }, v)) }))
  return h('form', { className: 'card', 'aria-label': 'New Kanban card', onSubmit: e => { e.preventDefault(); if (!busy) create() }, children: [
    h('h2', { children: 'New Kanban card' }),
    h('p', { children: 'Fill in the whole card here. After that you follow it on the Kanban board: progress shows as comments, and a card that needs you waits in Review.' }),
    h('div', { className: 'row', style: { alignItems: 'flex-end' }, children: [
      pick('Board', slug, boards.map(b => [b.slug, b.name]), v => { setLimits(null); set({ board: v, folder: null, chat_profile: null, waits_on: [] }) }),
      pick('Workflow', workflow, usable.map(t => [t.id, t.name]), v => set({ template_id: v })),
      pick('Profile', cardProfile, over.data.profiles.map(p => [p, p]), v => set({ chat_profile: v }))
    ] }),
    h('div', { className: 'notice', children: [
      h('label', { children: ['Your idea, in your own words (optional)', h('textarea', { value: idea, maxLength: 8000, disabled: waiting, placeholder: media ? 'What you want to see, as rough as you like. Name anything that must be in it.' : 'What bothers you or what you want, and anything that must stay as it is.', onChange: e => setIdea(e.target.value) })] }),
      h('div', { className: 'row', style: { marginTop: 8 }, children: [
        btn(waiting ? 'Preparing…' : made ? 'Prepare again' : 'Prepare card', prepare, { disabled: busy || waiting || idea.trim().length < 10 || !workflow }),
        h('span', { className: 'muted', children: 'Written by' }),
        h(WhoSelect, { value: drafter, options: ((models.data && models.data.options) || [{ id: 'profile-default', label: "This profile's default model", group: 'Hermes' }]).filter(o => o.id !== 'claude-code'), onChange: setDrafter, label: 'Model that writes the draft' })
      ] }),
      h('p', { className: 'muted', role: 'status', children: waiting ? (media ? 'Working out the details and writing the card.' : 'Reading the project and writing the card.') + ' This can take a few minutes; keep this form open. The boxes below open again when it is done.'
        : made ? 'Filled in below. Check it and change what you like: nothing starts until you press Create card.'
          : media ? 'A model adds detail to your idea (look, place, light, action, sound) and fills in the title and "What to do" below. You check it before anything starts.'
            : 'A model fills in the boxes below for you: title, "What to do", "Done when" and "Leave alone". You check them before anything starts.' }),
      draft && draft.status === 'failed' ? h('p', { className: 'err', role: 'alert', children: draft.error }) : null,
      made && made.questions.length ? h('div', { children: [h('strong', { children: 'Worth deciding first' }), h('ul', { children: made.questions.map((q, i) => h('li', { children: q }, i)) }),
        h('p', { className: 'muted', children: 'Add your answers to the idea and press Prepare again, or write them into "What to do".' })] }) : null,
      made && made.too_big ? h('p', { className: 'err', children: `This may be too big for one card. ${made.too_big}` }) : null,
      made && hadText ? h('button', { type: 'button', className: 'link', onClick: () => { set(draft.was); setDraft(null) }, children: 'Undo: put back what was in the form' }) : null
    ] }),
    h('div', { className: 'row', style: { margin: '8px 0' }, children: field('Title', h(Input, { value: f.title, maxLength: 200, disabled: waiting, onChange: e => set({ title: e.target.value }) })) }),
    media ? h('p', { className: 'muted', children: (chosen.mac_render ? 'Video waits while coding work is going on; comment "now" on the card to start it anyway. ' : chosen.next ? 'Two parts: you pick from the pictures on the card, then the video is made. ' : '') + 'The results are attached to the card, and you look at them before it is Done.' }) : null,
    h('label', { children: [media ? 'What to do, and how to tell it is done' : 'What to do', h('textarea', { value: f.task, disabled: waiting, onChange: e => set({ task: e.target.value }) })] }),
    media ? null : h('label', { style: { marginTop: 8 }, children: ['Done when (one checkable result per line)', h('textarea', { value: f.finish_line, disabled: waiting, placeholder: 'The choice is still there after closing and reopening the app\nThe full test suite passes', onChange: e => set({ finish_line: e.target.value }) })] }),
    media ? null : h('p', { className: 'muted', children: 'The reviewers mark each line as done or not, every round. A line that fails twice comes back to you early.' }),
    media ? null : h('label', { style: { marginTop: 8 }, children: ['Leave alone (one thing per line, only for this card)', h('textarea', { value: f.leave_alone, disabled: waiting, placeholder: 'The video player\nThe saved workouts', onChange: e => set({ leave_alone: e.target.value }) })] }),
    h('details', { open: limits !== null || undefined, children: [
      h('summary', { children: `Limits for every card on this board${savedLimits ? '' : ' (none yet)'}` }),
      h('label', { children: ['What no card here may do or change', h('textarea', { value: limits === null ? savedLimits : limits, maxLength: 2000, placeholder: 'Never touch the tablet.\nNo downloads without asking.', onChange: e => { setErr(''); setLimits(e.target.value) } })] }),
      h('div', { className: 'row', children: [btn('Save limits', saveLimits, { disabled: busy || !limitsChanged }), h('span', { className: 'muted', children: 'Unsaved changes are saved when you create the card.' })] })
    ] }),
    h('div', { className: 'row', style: { margin: '8px 0', alignItems: 'flex-end' }, children: [
      field(media ? 'Folder with reference files (full path, optional)' : 'Folder to work in (full path)', h(Input, { value: folder, onChange: e => set({ folder: e.target.value }) })),
      h('label', { children: ['Priority (higher goes first)', h('input', { type: 'number', value: f.priority, onChange: e => set({ priority: e.target.value }) })] })
    ] }),
    cards.data && cards.data.length ? h('details', { children: [
      h('summary', { children: `Wait for other cards first${f.waits_on.length ? ` (${f.waits_on.length})` : ''}` }),
      ...cards.data.map(c => h('div', { className: 'row', children: h('label', { style: { flexDirection: 'row' }, children: [
        h('input', { type: 'checkbox', checked: f.waits_on.includes(c.id), onChange: e => set({ waits_on: e.target.checked ? [...f.waits_on, c.id] : f.waits_on.filter(x => x !== c.id) }) }),
        `${c.title} (${c.status})`] }) }, c.id))
    ] }) : null,
    err ? h('p', { className: 'err', role: 'alert', children: err }) : null,
    h('div', { className: 'row', style: { marginTop: 10 }, children: [
      btn(busy ? 'Creating…' : 'Create card', create, { variant: 'default', disabled: busy || waiting || !f.title.trim() || !f.task.trim() || !workflow }),
      btn('Cancel', onDone, { disabled: busy })
    ] })
  ] })
}

function Runs({ ctx, templates, options, profile, session, apiReady }) {
  const runs = useQuery({ queryKey: [ID, 'runs'], queryFn: () => ctx.rest('/runs'), refetchInterval: 4000, retry: false })
  const [chosen, setChosen] = useState(null)
  const [making, setMaking] = useState(false)
  const sel = chosen || (runs.data && runs.data[0] && runs.data[0].id)
  return h(Fragment, { children: [h(Health, { ctx, onSelect: setChosen }),
    h('div', { style: { margin: '12px 0 0' }, children: making ? h(NewCard, { ctx, templates, onDone: () => setMaking(false) }) : btn('New Kanban card', () => setMaking(true)) }),
    h('div', { className: 'grid', children: [
    h('aside', { className: 'list', children: [
      h('h2', { children: 'Runs' }),
      ...(runs.data || []).map(r => h('div', { className: 'card ' + (r.id === sel ? 'sel' : ''), style: { cursor: 'pointer' }, onClick: () => setChosen(r.id), children: [
        h('div', { className: 'row spread', children: [h('strong', { children: (r.card && r.card.title) || r.session_title || r.name }), pill(r.awaiting === 'approval' && r.status === 'needs-you' ? 'approval' : r.status)] }),
        r.card ? h('span', { className: 'muted', children: `${r.name} · Kanban: ${r.card.board}` }) : null,
        r.session_title ? h('span', { className: 'muted', children: `${r.name} · ${r.profile}${r.slice ? ' · ' + r.slice : ''}${r.accepted ? ' · ' + r.accepted : ''}` }) : null,
        h('p', { className: 'muted', children: `${r.task.slice(0, 90)}${r.task.length > 90 ? '…' : ''}` }),
        h('span', { className: 'muted', children: ago(r.updated_at) })
      ] }, r.id)),
      runs.data && runs.data.length === 0 ? h('p', { children: 'No runs yet.' }) : null
    ] }),
    h('section', { children: [
      h('p', { className: 'muted', children: 'Start a run from any session: ask it to use a workflow (or set a default for the profile on the Workflows tab).' }),
      sel ? h(RunDetail, { ctx, runId: sel, options, profile, onSelect: setChosen }, sel) : null
    ] })
  ] })] })
}

const gateJsx = h, gateJsxs = h
// ---- Default-profile gate (same block in Site Studio, Provider limits and Workflows)
// These pages need the default profile's copy of the plugin: Hermes answers 404 "Plugin not found" for a profile
// without one. Opening the page from another profile starts a blank, unsaved draft chat in default (the sidebar's
// per-profile "+") and comes straight back here; the previous chat stays in the sidebar.
// The check follows where ctx.rest really goes (Desktop's api/plugins.ts): the focused chat's owner, else the
// window's own profile. host.state.profile can name "default" while calls go to another profile (2026-12-22).
const callProfileOf = (owner, windowProfile, shown) => (owner && owner.profile) || windowProfile || shown || 'default'
const callProfile = () => callProfileOf(host.state.focusedSessionOwner?.get(), host.state.gatewayProfile?.get(), host.state.profile.get())
function useCallProfile() {
  const shown = useValue(host.state.profile)
  const owner = useValue(host.state.focusedSessionOwner || host.state.profile)
  const windowProfile = useValue(host.state.gatewayProfile || host.state.profile)
  return callProfileOf(typeof owner === 'object' ? owner : null, windowProfile, shown)
}
const SWITCH_GUARD_MS = 15000          // one automatic try per click; a switch that didn't take shows the button
let lastSwitch = 0
let cameFrom = null                    // the profile the page was opened from, until the page is left

function DefaultProfileGate({ name, path, children }) {
  const profile = useCallProfile()
  const [state, setState] = useState('idle')          // idle | switching | failed
  async function toDefault() {
    if (typeof host.newChat !== 'function') { setState('failed'); return }
    lastSwitch = Date.now()
    cameFrom = profile
    setState('switching')
    try {
      // newChat waits for the app to serve the draft; come back here even if that never reports
      await Promise.race([host.newChat('default'), new Promise(done => setTimeout(done, 5000))])
      host.navigate(path)
    } catch (e) { setState('failed') }
  }
  useEffect(() => {
    if (profile === 'default') { if (state !== 'idle') setState('idle'); return }
    if (state === 'idle') {
      if (Date.now() - lastSwitch < SWITCH_GUARD_MS) setState('failed')
      else toDefault()
      return
    }
    if (state === 'failed') { cameFrom = null; return }
    const t = setTimeout(() => setState('failed'), 10000)
    return () => clearTimeout(t)
  }, [profile, state])
  if (profile === 'default') return gateJsx(InDefault, { children: children(cameFrom) })
  return gateJsx('div', { className: 'flex h-full items-center justify-center p-8', children:
    gateJsx('div', { className: 'max-w-md space-y-3 text-center', children: state !== 'failed'
      ? gateJsx('p', { role: 'status', className: 'text-sm text-(--ui-text-secondary)', children: `Opening ${name} in the default profile…` })
      : gateJsxs(Fragment, { children: [
        gateJsx('p', { className: 'text-sm font-semibold', children: `${name} runs in the default profile` }, 't'),
        gateJsx('p', { className: 'text-sm text-(--ui-text-secondary)', children: `Hermes is using the "${profile}" profile, so ${name} can't load here. Switching opens a new chat in the default profile; your current chat stays in the sidebar.` }, 'p'),
        gateJsx(Button, { size: 'sm', onClick: toDefault, children: `Switch to default and open ${name}` }, 'b')
      ] }) }) })
}

// The page itself, once calls reach the default profile. Leaving it forgets the profile it was opened from.
function InDefault({ children }) {
  useEffect(() => () => { cameFrom = null }, [])
  return children
}

// `from`: the profile the page was opened from, so its own default workflow stays editable here.
function Page({ ctx, from }) {
  const profile = from || 'default'
  const session = useValue(host.state.focusedStoredSessionId)
  const [tab, setTab] = useState('runs')
  const status = useQuery({ queryKey: [ID, 'status'], queryFn: () => ctx.rest('/status'), refetchInterval: 15000, retry: false })
  const templates = useQuery({ queryKey: [ID, 'templates'], queryFn: () => ctx.rest('/templates'), retry: false })
  const models = useQuery({ queryKey: [ID, 'models', profile], queryFn: () => ctx.rest('/models?chat_profile=' + encodeURIComponent(profile), { timeoutMs: 40000 }), staleTime: 120000, retry: false })
  const options = (models.data && models.data.options) || []
  const apiReady = !!(status.data && status.data.api_ready)
  return h('main', { className: 'wf2', children: [
    h('style', { children: css }),
    h('div', { className: 'row spread', children: [
      h('div', { children: [h('h1', { children: 'Workflows' }), h('p', { children: 'Build and tune your agent workflows here. Sessions use them: pick one in a session’s Workflow menu (next to the model), ask it to “use Build & Review”, or set a profile default.' })] }),
      h('span', { className: 'muted', children: status.data && status.data.mac_loaded ? `Local model server has ${status.data.mac_loaded} loaded` : '' })
    ] }),
    status.data && !apiReady ? h('div', { className: 'notice', children: 'One-time setup needed: the Hermes API server is off, so runs can’t start their sessions yet. Ask Claude Code to turn it on (it sets API_SERVER_ENABLED and a key in your .env, then restarts the gateway).' }) : null,
    status.error ? h('p', { className: 'err', children: 'The Workflows backend isn’t loaded. Restart Hermes after installing the plugin.' }) : null,
    h('nav', { className: 'row', 'aria-label': 'Workflows views', children: [
      btn('Runs', () => setTab('runs'), { variant: tab === 'runs' ? 'default' : 'outline' }),
      btn('Workflows', () => setTab('templates'), { variant: tab === 'templates' ? 'default' : 'outline' })
    ] }),
    tab === 'runs' ? h(Runs, { ctx, templates, options, profile, session, apiReady }) : h(Workflows, { ctx, templates, options, profile })
  ] })
}

// ---- Per-session picker in the message box (next to the model pill)
const enc = encodeURIComponent
// Chosen in a brand-new chat that has no session id yet. Applied when that chat gets its id; the server refuses it
// unless the session was created just now, so opening an existing chat can never inherit it.
let pendingPick = null   // { workflow, profile }
let pickError = null     // { sid, text }: why a new-chat choice could not be applied to that chat
let pickGen = 0          // bumped by every choice the owner makes; a pending automatic apply stops if it changes
const pickListeners = new Set()
function setPickError(v) { pickError = v; pickListeners.forEach(f => f()) }
const focusedProfile = () => (host.state.focusedSessionProfile && host.state.focusedSessionProfile.get()) || host.state.profile.get() || 'default'
const pickerCss = `.wf2pick{display:inline-flex;align-items:center;gap:4px;font-size:12px;color:var(--ui-text-secondary)}
.wf2pick select{height:26px;max-width:190px;border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:0 8px;
background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:12px;cursor:pointer}
.wf2pick select.on{border-color:var(--ui-accent);color:var(--ui-accent)}
.wf2pick option,.wf2pick optgroup,.wf2 select option,.wf2 select optgroup{background-color:var(--ui-bg-elevated,var(--ui-bg-primary));color:var(--ui-text-primary)}
.wf2pick option:checked,.wf2 select option:checked{background-color:var(--ui-bg-tertiary,var(--ui-bg-secondary));color:var(--ui-text-primary)}`

function SessionPicker({ ctx }) {
  const sid = useValue(host.state.focusedStoredSessionId)
  // The focused chat's OWN profile (a chat of another profile can be focused); the app profile is the fallback.
  const sessionProfile = useValue(host.state.focusedSessionProfile || host.state.profile)
  const appProfile = useValue(host.state.profile)
  const profile = sessionProfile || appProfile || 'default'
  const templates = useQuery({ queryKey: [ID, 'templates'], queryFn: () => ctx.rest('/templates'), staleTime: 30000, retry: false })
  const cur = useQuery({
    queryKey: [ID, 'session', sid || 'new', profile],
    queryFn: () => ctx.rest(`/session?session_id=${enc(sid || '')}&chat_profile=${enc(profile)}`),
    refetchInterval: 10000, retry: false          // picks up changes made by the workflow_use tool or a new chat
  })
  const [, force] = useState(0)
  const [err, setErr] = useState('')
  useEffect(() => { const f = () => force(n => n + 1); pickListeners.add(f); return () => { pickListeners.delete(f) } }, [])
  const d = cur.data || {}
  const profileDefault = d.source === 'profile' ? d.name : null
  const pending = pendingPick && pendingPick.profile === profile ? pendingPick.workflow : ''
  const value = sid ? (d.choice || '') : pending
  const on = sid ? !!d.workflow_id : (pending ? pending !== 'off' : !!profileDefault)
  async function pick(v) {
    setErr(''); pickGen++; setPickError(null)
    if (!sid) { pendingPick = v ? { workflow: v, profile } : null; force(n => n + 1); return }
    try { await ctx.rest('/session', { method: 'PUT', body: { session_id: sid, chat_profile: profile, workflow: v || null } }); cur.refetch() }
    catch (e) { setErr(errText(e)) }
  }
  const shownErr = err || (pickError && pickError.sid === sid ? pickError.text : '')
  return h('span', { className: 'wf2pick', title: shownErr || 'Workflow this session hands build, fix or picture/video requests to', children: [
    h('style', { children: pickerCss }),
    h('select', { 'aria-label': 'Workflow for this session', className: on ? 'on' : '', value, onChange: e => pick(e.target.value), children: [
      h('option', { value: '', children: profileDefault ? `Workflow: ${profileDefault} (profile default)` : 'Workflow: none' }, ''),
      ...(templates.data || []).filter(t => !t.part_of).map(t => h('option', { value: t.id, children: `Workflow: ${t.name}` }, t.id)),
      h('option', { value: 'off', children: 'No workflow (even if the profile has one)' }, 'off')
    ] })
  ] })
}

// Desktop publishes the new chat's id before Hermes writes its session row, so the server may answer NOT_YET (425):
// keep retrying for up to 30 s. This window holds the single-use `arm` token and names the chat its send created; the
// server only accepts a session that did not exist when the send armed the pick and started after it, and never
// overwrites a choice made directly in that chat. The chat's first turn waits briefly for this. A newer choice here
// stops the retries.
async function applyPick(ctx, sid, p) {
  const gen = pickGen
  setPickError(null)
  for (let i = 0; i < 20; i++) {
    if (gen !== pickGen) return
    try {
      await ctx.rest('/session', { method: 'PUT', body: { session_id: sid, chat_profile: p.profile, only_if_new: true, arm: p.arm } })
      return
    } catch (e) {
      const notYet = (e && e.status === 425) || /NOT_YET/.test(String((e && (e.detail || e.message)) || ''))
      if (gen !== pickGen) return
      if (!notYet) { setPickError({ sid, text: 'Workflow choice not applied: ' + errText(e) }); return }
      await new Promise(r => setTimeout(r, 1500))
    }
  }
  if (gen === pickGen) setPickError({ sid, text: 'Workflow choice not applied: the new chat never stored its first message.' })
}

function applyPendingPick(ctx) {
  let prev = host.state.focusedStoredSessionId.get()
  return host.state.focusedStoredSessionId.listen(next => {
    if (!prev && next && pendingPick) {
      const p = pendingPick
      pendingPick = null
      // Only a chat created by SENDING from the new-chat box (armed by the middleware below) gets the choice;
      // opening an existing chat never does.
      if (p.armError) setPickError({ sid: next, text: 'Workflow choice not applied: ' + p.armError })
      // Only within seconds of the send (the chat it creates appears that fast); a later switch to some other
      // new chat after a failed or cancelled send never gets the pick (the server checks the same window).
      else if (p.arm && Date.now() - p.armedAt < 30000 && p.profile === focusedProfile()) applyPick(ctx, next, p)
    } else if (prev && next !== prev) {
      pendingPick = null       // switched to another existing chat: don't carry a new-chat pick over
    }
    prev = next
  })
}

// ---- "Fresh chat": one click starts a new chat in this chat's profile and moves this chat's plan, workflow choice
// and open runs there. Desktop's own new chat + first message create it (an ordinary chat in the sidebar); this window
// holds the single-use token and names the chat its message created, like a new-chat workflow pick.
let pendingCarry = null      // { token, profile, from, at, sent }
const sleep = ms => new Promise(r => setTimeout(r, ms))

function FreshChatButton({ ctx }) {
  const sid = useValue(host.state.focusedStoredSessionId)
  const sessionProfile = useValue(host.state.focusedSessionProfile || host.state.profile)
  const appProfile = useValue(host.state.profile)
  const profile = sessionProfile || appProfile || 'default'
  const [busy, setBusy] = useState(false)
  if (!sid || typeof host.newChat !== 'function' || !host.composer || typeof host.composer.submit !== 'function') return null
  async function go() {
    if (busy) return
    if (!window.confirm('Start a fresh chat and move this chat\'s plan, workflow and open runs to it?\n\n' +
      'The new chat opens with a catch-up; this chat stays as it is (it just won\'t get the run notes any more).')) return
    setBusy(true)
    try {
      const out = await ctx.rest('/carry/arm', { method: 'POST', body: { session_id: sid, chat_profile: profile } })
      pendingCarry = { token: out.token, profile, from: sid, at: Date.now(), sent: false }
      host.newChat(profile)
      for (let i = 0; i < 40 && !pendingCarry.sent; i++) {      // the new chat's message box mounts a moment later
        await sleep(i ? 250 : 400)
        if (host.composer.submit('new', out.message)) pendingCarry.sent = true
      }
      if (!pendingCarry.sent) {
        pendingCarry = null
        host.notify({ kind: 'error', message: 'Fresh chat: the new chat did not open, so nothing was moved.' })
      }
    } catch (e) {
      pendingCarry = null
      host.notify({ kind: 'error', message: 'Fresh chat: ' + errText(e) })
    } finally { setBusy(false) }
  }
  return h('button', { type: 'button', className: 'wf2fresh', disabled: busy, onClick: go,
    title: 'Start a fresh chat that carries on this chat\'s plan, workflow and runs (keeps context small)',
    children: [h('style', { children: freshCss }), busy ? 'Opening...' : '↻ Fresh chat'] })
}
const freshCss = `.wf2fresh{height:26px;border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:0 10px;
background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}
.wf2fresh:hover{border-color:var(--ui-accent);color:var(--ui-accent)}.wf2fresh:disabled{opacity:.6;cursor:default}`

async function applyCarry(ctx, sid, p) {
  for (let i = 0; i < 24; i++) {
    if (pendingCarry !== p) return
    try {
      const out = await ctx.rest('/carry', { method: 'PUT', body: { token: p.token, session_id: sid, chat_profile: p.profile } })
      pendingCarry = null
      const n = (out.runs || []).length
      host.notify({ kind: 'info', message: 'Fresh chat: moved ' + [out.plan ? 'the plan' : '', 'the workflow choice',
        n ? `${n} open run${n > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ') + ' here.' })
      return
    } catch (e) {
      const notYet = (e && e.status === 425) || /NOT_YET/.test(String((e && (e.detail || e.message)) || ''))
      if (!notYet) {
        // Some other chat got focus first (an old chat, or another window's new chat): keep waiting for this click's one.
        if (/already existed|wasn't started by this Fresh chat click/.test(errText(e))) return
        pendingCarry = null
        host.notify({ kind: 'error', message: 'Fresh chat: ' + errText(e) })
        return
      }
      await sleep(1000)
    }
  }
  if (pendingCarry === p) { pendingCarry = null; host.notify({ kind: 'error', message: 'Fresh chat: the new chat never stored its first message, so nothing was moved.' }) }
}

function watchCarry(ctx) {
  return host.state.focusedStoredSessionId.listen(next => {
    const p = pendingCarry
    if (p && p.sent && next && next !== p.from) {
      if (Date.now() - p.at > 60000) { pendingCarry = null; return }
      applyCarry(ctx, next, p)
    }
  })
}

export default {
  id: ID,
  name: 'Workflows',
  register(ctx) {
    ctx.register({ id: 'session-picker', area: COMPOSER_AREAS.actions, render: () => h(SessionPicker, { ctx }) })
    // Arms a new-chat pick at the moment its first message is sent (the chat has no session id yet): the server
    // records which sessions already exist, so only one created by this send can take the pick. Never changes or
    // cancels the draft; waits at most 3 s.
    ctx.register({ id: 'arm-new-chat-pick', area: COMPOSER_AREAS.middleware, data: { handler: async draft => {
      const p = pendingPick
      // A long paste becomes an attachment, so the typed text can be empty: an attachment-only send still arms.
      const hasContent = draft && typeof draft.text === 'string' &&
        (draft.text.trim() || (Array.isArray(draft.attachments) && draft.attachments.length > 0))
      if (p && !host.state.focusedStoredSessionId.get() && hasContent) {
        p.arm = null; p.armError = null
        p.armedAt = Date.now()
        try {
          const out = await Promise.race([
            ctx.rest('/session/arm', { method: 'POST', body: { chat_profile: p.profile, workflow: p.workflow } }),
            new Promise((_, rej) => setTimeout(() => rej(new Error('the Workflows backend did not answer')), 3000))])
          p.arm = out && out.arm
        } catch (e) { p.armError = errText(e) }
      }
      return draft
    } } })
    const stop = applyPendingPick(ctx)
    if (ctx.onDispose) ctx.onDispose(stop)
    ctx.register({ id: 'fresh-chat', area: COMPOSER_AREAS.actions, render: () => h(FreshChatButton, { ctx }) })
    const stopCarry = watchCarry(ctx)
    if (ctx.onDispose) ctx.onDispose(stopCarry)
    loadCardNames(ctx)
    const again = setInterval(() => loadCardNames(ctx), 60000)
    if (ctx.onDispose) ctx.onDispose(() => clearInterval(again))
    // By name, not the SDK's KANBAN_CARD_AREAS: importing a name an older Desktop lacks would break the whole page.
    ctx.register({ id: 'card-workflow', area: 'kanban.card.badges', data: { decorate: cardBadge } })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Workflows', codicon: 'git-pull-request' } })
    ctx.register({ id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => h(DefaultProfileGate, { name: 'Workflows', path: PATH, children: from => h(Page, { ctx, from }) }) })
    ctx.register({ id: 'open', area: PALETTE_AREA, data: { label: 'Open Workflows', onSelect: () => host.navigate(PATH) } })
  }
}
