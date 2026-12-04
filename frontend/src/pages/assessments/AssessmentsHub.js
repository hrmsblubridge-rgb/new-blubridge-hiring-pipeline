import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { ArrowLeft, Plus, X, Copy, DownloadSimple, Key, CaretUp, CaretDown, Exam, ListChecks, Users, ChartBar, CalendarBlank, ShieldCheck, MagnifyingGlass, ClipboardText, CheckCircle } from '@phosphor-icons/react';
import RoundsManager from './RoundsManager';

const API = process.env.REACT_APP_BACKEND_URL;
const ax = axios.create({ baseURL: `${API}/api/assess/admin`, withCredentials: true });
const err = (e, f) => { const d = e.response?.data?.detail; toast.error((d && typeof d === 'object' ? d.message : d) || f || 'Failed'); };
const inp = 'w-full bg-[#18181b] border border-[#27272a] rounded-md px-3 py-2 text-sm text-white outline-none focus:border-indigo-500';
const STATUS = { draft: 'bg-zinc-800 text-zinc-300', published: 'bg-emerald-900/40 text-emerald-300', paused: 'bg-amber-900/40 text-amber-300', closed: 'bg-rose-900/40 text-rose-300' };

const TABS = [
    { k: 'campaigns', label: 'Test Campaigns', icon: Exam },
    { k: 'rounds', label: 'Create Rounds', icon: ListChecks },
    { k: 'candidates', label: 'Candidate List', icon: Users },
    { k: 'results', label: 'Results', icon: ChartBar },
];

export default function AssessmentsHub() {
    const navigate = useNavigate();
    const [tab, setTab] = useState('campaigns');
    return (
        <div className="min-h-screen bg-[#0a0a0a] text-white assess-dark" data-testid="assessments-hub">
            <style>{`.app-shell .assess-dark input,.app-shell .assess-dark textarea,.app-shell .assess-dark select{background:#fffdf7 !important;color:#1a2332 !important;border:1px solid #d6d4c8 !important}.app-shell .assess-dark input::placeholder,.app-shell .assess-dark textarea::placeholder{color:#9a968a !important}.app-shell .assess-dark option{color:#1a2332;background:#fffdf7}.app-shell .assess-dark button[class*="bg-indigo"],.app-shell .assess-dark button[class*="bg-emerald"],.app-shell .assess-dark button[class*="bg-amber"],.app-shell .assess-dark button[class*="bg-rose"],.app-shell .assess-dark button[class*="bg-slate-8"]{color:#fff !important}`}</style>
            <header className="border-b border-zinc-800 px-8 py-5 flex items-center gap-4">
                <button onClick={() => navigate('/home')} data-testid="back-btn" className="p-2 hover:bg-zinc-800 rounded"><ArrowLeft size={20} /></button>
                <div><h1 className="text-xl font-semibold tracking-tight">Online Assessments</h1>
                    <p className="text-xs text-zinc-500">Development module · isolated from the hiring pipeline</p></div>
            </header>
            <div className="border-b border-zinc-800 px-6 flex gap-1 overflow-x-auto">
                {TABS.map(t => (<button key={t.k} onClick={() => setTab(t.k)} data-testid={`tab-${t.k}`}
                    className={`flex items-center gap-2 px-5 py-3 text-sm whitespace-nowrap border-b-2 ${tab === t.k ? 'border-indigo-500 text-white' : 'border-transparent text-zinc-500 hover:text-zinc-300'}`}>
                    <t.icon size={16} weight="duotone" /> {t.label}</button>))}
            </div>
            <main className="max-w-6xl mx-auto px-6 py-8">
                {tab === 'campaigns' && <CampaignsTab />}
                {tab === 'rounds' && <RoundsManager />}
                {tab === 'candidates' && <CandidatesTab />}
                {tab === 'results' && <ResultsTab />}
            </main>
        </div>
    );
}

function Field({ label, children }) { return (<label className="block mb-4"><span className="text-xs text-zinc-400 mb-1.5 block">{label}</span>{children}</label>); }
function Modal({ title, onClose, children, wide }) {
    return (<div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
        <div className={`bg-zinc-950 border border-zinc-800 rounded-lg w-full ${wide ? 'max-w-2xl' : 'max-w-md'} max-h-[90vh] overflow-y-auto p-6`}>
            <div className="flex justify-between mb-5"><h3 className="text-lg font-semibold">{title}</h3><button onClick={onClose}><X size={18} /></button></div>
            {children}</div></div>);
}

// ───────── Test Campaigns ─────────
function CampaignsTab() {
    const [stats, setStats] = useState(null);
    const [campaigns, setCampaigns] = useState([]);
    const [editing, setEditing] = useState(null);
    const load = useCallback(async () => {
        try { const [d, c] = await Promise.all([ax.get('/dashboard'), ax.get('/campaigns')]); setStats(d.data); setCampaigns(c.data.campaigns || []); } catch (e) { err(e); }
    }, []);
    useEffect(() => { load(); }, [load]);
    const setStatus = async (id, status) => { try { await ax.post(`/campaigns/${id}/status`, { status }); toast.success(status); load(); } catch (e) { err(e); } };
    const copyLink = (c) => { const url = `${window.location.origin}/assessment/${c.slug || c.id}`; navigator.clipboard.writeText(url).then(() => toast.success('Candidate link copied')).catch(() => toast.message(url)); };
    const STAT = [['campaigns', 'Campaigns'], ['candidates', 'Candidates'], ['completed_attempts', 'Completed'], ['incidents', 'Incidents']];
    return (
        <div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8" data-testid="stats-row">
                {STAT.map(([k, l]) => (<div key={k} className="bg-zinc-900 border border-zinc-800 rounded-lg p-5">
                    <div className="text-3xl font-bold" data-testid={`stat-${k}`}>{stats ? stats[k] : '—'}</div><div className="text-xs text-zinc-500 mt-1">{l}</div></div>))}
            </div>
            <div className="flex justify-between items-center mb-4">
                <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-400">Campaigns</h2>
                <button onClick={() => setEditing({ name: '', job_role: '', description: '', login_method: 'password', round_ids: [], form_fields: [] })} data-testid="new-campaign-btn" className="flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> New Campaign</button>
            </div>
            {campaigns.length === 0 ? <div className="text-center py-16 text-zinc-600" data-testid="empty-campaigns">No campaigns yet.</div> : (
                <div className="space-y-3" data-testid="campaign-list">
                    {campaigns.map(c => (<div key={c.id} className="bg-zinc-900 border border-zinc-800 rounded-lg px-5 py-4" data-testid={`campaign-${c.id}`}>
                        <div className="flex items-center gap-3 flex-wrap">
                            <span className="font-medium">{c.name}</span>
                            <span className={`px-2 py-0.5 text-[10px] uppercase font-semibold rounded ${STATUS[c.status] || STATUS.draft}`} data-testid={`campaign-status-${c.id}`}>{c.status}</span>
                            <div className="ml-auto flex gap-2">
                                <button onClick={() => copyLink(c)} data-testid={`copy-link-${c.id}`} className="flex items-center gap-1 px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 rounded text-xs"><Copy size={13} /> Link</button>
                                <button onClick={() => setEditing(c)} className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 rounded text-xs">Edit</button>
                                {c.status !== 'published' && <button onClick={() => setStatus(c.id, 'published')} data-testid={`publish-campaign-${c.id}`} className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 rounded text-xs font-medium">Publish</button>}
                                {c.status === 'published' && <button onClick={() => setStatus(c.id, 'paused')} className="px-3 py-1.5 bg-amber-700 hover:bg-amber-600 rounded text-xs">Pause</button>}
                                {c.status === 'paused' && <button onClick={() => setStatus(c.id, 'published')} className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 rounded text-xs">Resume</button>}
                            </div>
                        </div>
                        <div className="text-xs text-zinc-500 mt-2 flex gap-4 flex-wrap"><span>{c.job_role || 'No role'}</span><span>{c.login_method} login</span><span>{c.round_count} rounds</span><span>{c.candidate_count} candidates</span>{c.slug && <span className="text-zinc-400">/assessment/{c.slug}</span>}</div>
                    </div>))}
                </div>
            )}
            {editing && <CampaignModal campaign={editing} onClose={() => { setEditing(null); load(); }} />}
        </div>
    );
}

function CampaignModal({ campaign, onClose }) {
    const [f, setF] = useState({ ...campaign, round_ids: campaign.round_ids || [] });
    const [avail, setAvail] = useState([]);
    const [loadingAvail, setLoadingAvail] = useState(true);
    const up = (k, v) => setF({ ...f, [k]: v });
    useEffect(() => { ax.get('/rounds-available').then(r => setAvail(r.data.rounds || [])).catch(() => {}).finally(() => setLoadingAvail(false)); }, []);
    const toggle = (rid) => up('round_ids', f.round_ids.includes(rid) ? f.round_ids.filter(x => x !== rid) : [...f.round_ids, rid]);
    const move = (i, d) => { const a = [...f.round_ids]; const j = i + d; if (j < 0 || j >= a.length) return; [a[i], a[j]] = [a[j], a[i]]; up('round_ids', a); };
    const save = async () => {
        if (!f.name.trim()) { toast.error('Name required'); return; }
        try { if (f.id) await ax.put(`/campaigns/${f.id}`, f); else await ax.post('/campaigns', f); toast.success('Saved'); onClose(); } catch (e) { err(e); }
    };
    const nameOf = (rid) => avail.find(r => r.id === rid)?.name || '(unpublished round)';
    return (
        <Modal title={f.id ? 'Edit Campaign' : 'New Campaign'} onClose={onClose} wide>
            <div className="grid grid-cols-2 gap-4">
                <Field label="Campaign Name *"><input className={inp} data-testid="campaign-name-input" value={f.name} onChange={e => up('name', e.target.value)} /></Field>
                <Field label="Job Role"><input className={inp} value={f.job_role} onChange={e => up('job_role', e.target.value)} placeholder="Must match a Hiring Website job role" /></Field>
            </div>
            {f.id && <Field label="Candidate URL Slug"><div className="flex gap-2 items-center">
                <input className={inp} data-testid="campaign-slug-input" value={f.slug || ''} onChange={e => up('slug', e.target.value)} placeholder="auto-generated from name" />
                <button type="button" onClick={() => { const url = `${window.location.origin}/assessment/${f.slug || f.id}`; navigator.clipboard.writeText(url).then(() => toast.success('Link copied')).catch(() => toast.message(url)); }} data-testid="campaign-copy-link" className="px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-xs whitespace-nowrap flex items-center gap-1"><Copy size={13} /> Copy Link</button>
            </div><p className="text-[11px] text-zinc-500 mt-1">{window.location.origin}/assessment/{f.slug || f.id}</p></Field>}
            <Field label="Description"><textarea className={inp} rows={2} value={f.description} onChange={e => up('description', e.target.value)} /></Field>
            <Field label="Candidate Login Method"><select className={inp} data-testid="campaign-login-select" value={f.login_method} onChange={e => up('login_method', e.target.value)}>
                <option value="password">Email + Unique Password</option><option value="phone">Email + Registered Phone</option><option value="otp">Email + OTP (mocked)</option></select></Field>
            <div className="mb-4">
                <span className="text-xs text-zinc-400 mb-1.5 block">Selected Rounds (in order) — the first round's form is collected once</span>
                <div className="border border-zinc-800 rounded-lg p-3 mb-3" data-testid="selected-rounds">
                    {f.round_ids.length === 0 ? <p className="text-xs text-zinc-600">None selected.</p> :
                        f.round_ids.map((rid, i) => (<div key={rid} className="flex items-center gap-2 py-1">
                            <span className="text-xs text-zinc-500 w-5">{i + 1}.</span><span className="text-sm flex-1 text-zinc-100">{nameOf(rid)}</span>
                            <button onClick={() => move(i, -1)} className="p-1 text-zinc-500 hover:text-white"><CaretUp size={14} /></button>
                            <button onClick={() => move(i, 1)} className="p-1 text-zinc-500 hover:text-white"><CaretDown size={14} /></button>
                            <button onClick={() => toggle(rid)} className="p-1 text-zinc-500 hover:text-rose-400"><X size={14} /></button></div>))}
                </div>
                <span className="text-xs text-zinc-500 mb-1.5 block">Available published rounds (click to add):</span>
                <div className="flex flex-wrap gap-2" data-testid="available-rounds">
                    {avail.filter(r => !f.round_ids.includes(r.id)).map(r => (
                        <button key={r.id} onClick={() => toggle(r.id)} data-testid={`avail-round-${r.id}`} className="px-3 py-1.5 bg-indigo-700 hover:bg-indigo-600 text-white rounded text-xs">+ {r.name} ({r.question_count}q)</button>))}
                    {avail.length === 0 && !loadingAvail && <p className="text-xs text-zinc-600">No published rounds yet — create & publish rounds in "Create Rounds".</p>}
                    {loadingAvail && <p className="text-xs text-zinc-500">Loading rounds…</p>}
                </div>
            </div>
            <button onClick={save} data-testid="create-campaign-submit" className="w-full py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium">Save Campaign</button>
        </Modal>
    );
}

// ───────── Candidate List ─────────
function CampaignPicker({ value, onChange, testid }) {
    const [campaigns, setCampaigns] = useState([]);
    const [loading, setLoading] = useState(true);
    const didDefault = useState({ done: false })[0];
    useEffect(() => {
        let alive = true;
        ax.get('/campaigns').then(r => {
            if (!alive) return;
            const list = r.data.campaigns || [];
            setCampaigns(list); setLoading(false);
            if (!didDefault.done) { didDefault.done = true; onChange(cur => cur || (list[0]?.id || '')); }
        }).catch(() => setLoading(false));
        return () => { alive = false; };
    }, []); // eslint-disable-line
    return (<select className={inp + ' max-w-xs'} value={value} onChange={e => onChange(e.target.value)} data-testid={testid} disabled={loading}>
        <option value="">{loading ? 'Loading…' : 'Select campaign…'}</option>{campaigns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>);
}

// ───────── Candidate List ─────────
function CandidatesTab() {
    const [cid, setCid] = useState('');
    const [list, setList] = useState([]);
    const [total, setTotal] = useState(0);
    const [page, setPage] = useState(1);
    const [qInput, setQInput] = useState('');
    const [q, setQ] = useState('');
    const [statusF, setStatusF] = useState('');
    const [dateFrom, setDateFrom] = useState('');
    const [dateTo, setDateTo] = useState('');
    const [loading, setLoading] = useState(false);
    const reqRef = useRef(0);
    const [rounds, setRounds] = useState([]);
    const [add, setAdd] = useState(false);
    const [bulk, setBulk] = useState(false);
    const [cred, setCred] = useState(null);
    const [authz, setAuthz] = useState(null);
    const [edit, setEdit] = useState(null);
    const [method, setMethod] = useState('password');
    const pageSize = 25;
    const load = useCallback(async () => {
        if (!cid) { setList([]); return; }
        const rid = ++reqRef.current; setLoading(true);
        try {
            const [c, det] = await Promise.all([
                ax.get(`/campaigns/${cid}/candidates`, { params: { q, status: statusF, date_from: dateFrom, date_to: dateTo, page, page_size: pageSize } }),
                ax.get(`/campaigns/${cid}`)]);
            if (rid !== reqRef.current) return;
            setList(c.data.candidates || []); setTotal(c.data.total || 0);
            setMethod(det.data.login_method); setRounds(det.data.rounds || []);
        } catch (e) { if (rid === reqRef.current) err(e); } finally { if (rid === reqRef.current) setLoading(false); }
    }, [cid, q, statusF, dateFrom, dateTo, page]);
    useEffect(() => { load(); }, [load]);
    useEffect(() => { const t = setTimeout(() => setQ(qInput), 350); return () => clearTimeout(t); }, [qInput]);
    useEffect(() => { setPage(1); }, [cid, q, statusF, dateFrom, dateTo]);
    const reissue = async (id) => { try { const r = await ax.post(`/candidates/${id}/reissue-password`); setCred(r.data.temp_password); } catch (e) { err(e); } };
    const setDate = async (id, test_date) => { if (!test_date) return; try { await ax.post(`/candidates/${id}/test-date`, { test_date }); toast.success('Test date saved'); load(); } catch (e) { err(e); } };
    const archive = async (id) => { try { await ax.post(`/candidates/${id}/archive`); toast.success('Archived (history preserved)'); load(); } catch (e) { err(e); } };
    const pages = Math.max(1, Math.ceil(total / pageSize));
    return (
        <div>
            <div className="flex justify-between items-center mb-4 gap-3 flex-wrap">
                <CampaignPicker value={cid} onChange={setCid} testid="cand-campaign-picker" />
                {cid && <div className="flex gap-2"><button onClick={() => setBulk(true)} data-testid="bulk-upload-btn" className="px-4 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm">Bulk Upload</button>
                    <button onClick={() => setAdd(true)} data-testid="add-candidate-btn" className="px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium flex items-center gap-1"><Plus size={14} /> Add Candidate</button></div>}
            </div>
            {cid && <div className="flex gap-2 mb-4 flex-wrap items-center">
                <div className="relative"><MagnifyingGlass size={14} className="absolute left-2.5 top-2.5 text-zinc-500" /><input className={inp.replace('w-full', '') + ' pl-8 w-56'} placeholder="Search name / email / phone / role" value={qInput} data-testid="cand-search" onChange={e => setQInput(e.target.value)} /></div>
                <select className={inp.replace('w-full', '') + ' w-44'} value={statusF} data-testid="cand-status-filter" onChange={e => setStatusF(e.target.value)}>
                    <option value="">All candidates</option><option value="attended">Attended</option><option value="not_attended">Not attended</option><option value="in_progress">In progress</option><option value="completed">Completed</option></select>
                <label className="text-xs text-zinc-500 flex items-center gap-1">From <input type="date" className={inp.replace('w-full', '') + ' w-36'} value={dateFrom} data-testid="cand-date-from" onChange={e => setDateFrom(e.target.value)} /></label>
                <label className="text-xs text-zinc-500 flex items-center gap-1">To <input type="date" className={inp.replace('w-full', '') + ' w-36'} value={dateTo} data-testid="cand-date-to" onChange={e => setDateTo(e.target.value)} /></label>
                {(qInput || statusF || dateFrom || dateTo) && <button onClick={() => { setQInput(''); setQ(''); setStatusF(''); setDateFrom(''); setDateTo(''); }} data-testid="cand-clear-filters" className="text-xs px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded">Clear Filters</button>}
                {loading && <span className="text-xs text-indigo-400" data-testid="cand-loading">Loading…</span>}
                <span className="text-xs text-zinc-500 ml-auto">{total} candidate(s)</span>
            </div>}
            {!cid ? <div className="text-center py-16 text-zinc-600">Pick a campaign to manage its candidates.</div> :
                list.length === 0 ? <div className="text-center py-16 text-zinc-600">No candidates found.</div> : (
                <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="candidates-table">
                    <thead><tr className="text-left text-xs text-zinc-500 border-b border-zinc-800"><th className="py-2 pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Job Role</th><th className="pr-4">Login</th><th className="pr-4">Test Date (IST)</th><th className="pr-4">Status</th><th></th></tr></thead>
                    <tbody>{list.map(c => (<tr key={c.id} className="border-b border-zinc-900" data-testid={`candidate-${c.id}`}>
                        <td className="py-2.5 pr-4">{c.name}{c.archived && <span className="ml-2 text-[10px] text-zinc-500">(archived)</span>}</td><td className="pr-4 text-zinc-400">{c.email}</td>
                        <td className="pr-4 text-zinc-300" data-testid={`cand-role-${c.id}`}>{c.job_role || <span className="text-zinc-600">—</span>}</td>
                        <td className="pr-4 text-xs text-zinc-400">{c.use_phone_as_password === true ? 'Phone' : c.use_phone_as_password === false ? 'Password' : 'Default'}</td>
                        <td className="pr-4"><input key={`td-${c.id}-${c.test_date || ''}`} type="date" defaultValue={c.test_date || ''} data-testid={`test-date-${c.id}`} onBlur={e => { if (e.target.value && e.target.value !== (c.test_date || '')) setDate(c.id, e.target.value); }} className={inp + ' !py-1 !px-2 w-40'} /></td>
                        <td className="pr-4 text-xs">{c.attended ? <span className="text-emerald-400">{c.status}</span> : <span className="text-zinc-500">not attended</span>}</td>
                        <td className="text-right whitespace-nowrap">
                            <button onClick={() => setEdit(c)} data-testid={`edit-${c.id}`} className="text-xs text-sky-400 mr-3">Edit</button>
                            <button onClick={() => setAuthz(c)} data-testid={`authorize-${c.id}`} className="text-xs text-amber-400 inline-flex items-center gap-1 mr-3"><ShieldCheck size={13} /> Authorize</button>
                            {method === 'password' && <button onClick={() => reissue(c.id)} className="text-xs text-indigo-400 inline-flex items-center gap-1 mr-3"><Key size={13} /> Reissue</button>}
                            {!c.archived && <button onClick={() => archive(c.id)} data-testid={`archive-${c.id}`} className="text-xs text-rose-400">Archive</button>}
                        </td></tr>))}</tbody>
                </table></div>)}
            {pages > 1 && <div className="flex items-center gap-3 justify-end mt-4 text-sm">
                <button disabled={page <= 1} data-testid="cand-prev" onClick={() => setPage(p => p - 1)} className="px-3 py-1.5 bg-zinc-800 rounded disabled:opacity-40">Prev</button>
                <span className="text-zinc-500">Page {page} / {pages}</span>
                <button disabled={page >= pages} data-testid="cand-next" onClick={() => setPage(p => p + 1)} className="px-3 py-1.5 bg-zinc-800 rounded disabled:opacity-40">Next</button></div>}
            {add && <AddCandidate cid={cid} onClose={() => { setAdd(false); load(); }} onCred={setCred} />}
            {bulk && <BulkCandidate cid={cid} onClose={() => { setBulk(false); load(); }} />}
            {edit && <EditCandidate cand={edit} onClose={() => { setEdit(null); load(); }} />}
            {authz && <AuthorizeModal cid={cid} cand={authz} rounds={rounds} onClose={() => { setAuthz(null); load(); }} />}
            {cred && <Modal title="Temporary Password" onClose={() => setCred(null)}><code className="block bg-zinc-900 border border-zinc-800 rounded px-4 py-3 text-indigo-300 text-lg" data-testid="temp-password">{cred}</code>
                <button onClick={() => setCred(null)} className="w-full mt-4 py-2.5 bg-zinc-800 rounded">Done</button></Modal>}
        </div>
    );
}

function AddCandidate({ cid, onClose, onCred }) {
    const [f, setF] = useState({ campaign_id: cid || '', name: '', email: '', phone: '', job_role: '', test_date: '', use_phone_as_password: true, password: '' });
    const [campaigns, setCampaigns] = useState([]);
    const [busy, setBusy] = useState(false);
    const [conflicts, setConflicts] = useState([]);
    useEffect(() => { ax.get('/campaigns').then(r => setCampaigns(r.data.campaigns || [])).catch(() => {}); }, []);
    const save = async () => {
        if (!f.campaign_id) { toast.error('Select a test campaign'); return; }
        if (!f.name || !f.email || !f.phone || !f.test_date) { toast.error('Name, email, phone and test date are required'); return; }
        if (f.use_phone_as_password === false && !f.password) { toast.error('A separate password is required when "Use phone as password" is No'); return; }
        setBusy(true); setConflicts([]);
        try { const r = await ax.post(`/campaigns/${f.campaign_id}/candidates`, f); if (r.data.temp_password) onCred(r.data.temp_password); toast.success('Added'); onClose(); }
        catch (e) { const d = e.response?.data?.detail; if (d && typeof d === 'object' && d.conflicts) setConflicts(d.conflicts); err(e); }
        finally { setBusy(false); }
    };
    return (<Modal title="Add Candidate" onClose={onClose}>
        <Field label="Test Campaign *">
            <select className={inp} data-testid="add-cand-campaign" value={f.campaign_id} onChange={e => setF({ ...f, campaign_id: e.target.value })}>
                <option value="">Select campaign…</option>
                {campaigns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select></Field>
        <Field label="Candidate Name *"><input className={inp} data-testid="cand-name" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Job Role"><input className={inp} data-testid="cand-job-role" value={f.job_role} onChange={e => setF({ ...f, job_role: e.target.value })} placeholder="Must match a Hiring Website job role (optional)" /></Field>
        <Field label="Email Address *"><input className={inp} data-testid="cand-email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Registered Phone Number *"><input className={inp} data-testid="cand-phone" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></Field>
        <Field label="Assigned Test Date (IST) *"><input type="date" className={inp} data-testid="cand-test-date" value={f.test_date} onChange={e => setF({ ...f, test_date: e.target.value })} /></Field>
        <Field label="Use Phone Number as Password">
            <select className={inp} data-testid="cand-use-phone" value={f.use_phone_as_password ? 'yes' : 'no'} onChange={e => setF({ ...f, use_phone_as_password: e.target.value === 'yes' })}>
                <option value="yes">Yes — registered phone is the password</option>
                <option value="no">No — set a separate test password</option>
            </select></Field>
        {f.use_phone_as_password === false && <Field label="Separate Test Password *"><input className={inp} data-testid="cand-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></Field>}
        {conflicts.length > 0 && <div className="mb-3 rounded border border-rose-300 bg-rose-50 p-2.5 text-xs" data-testid="dup-conflicts">
            <div className="text-rose-800 font-semibold mb-1">Duplicate candidate — creation blocked:</div>
            {conflicts.map((c, i) => <div key={i} className="text-rose-700">{c.fields.join(' & ')} matches <b>{c.candidate.name}</b> &lt;{c.candidate.email}&gt; {c.candidate.phone}{c.candidate.archived ? ' (archived)' : ''}</div>)}
            <div className="text-rose-600 mt-1">To let this person take another campaign, use "Allow Another Test → different campaign".</div>
        </div>}
        <button onClick={save} disabled={busy} data-testid="save-candidate" className="w-full py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium disabled:opacity-60">{busy ? 'Saving…' : 'Add Candidate'}</button></Modal>);
}

function EditCandidate({ cand, onClose }) {
    const [f, setF] = useState({ name: cand.name || '', email: cand.email || '', phone: cand.phone || '', job_role: cand.job_role || '', test_date: cand.test_date || '', use_phone_as_password: cand.use_phone_as_password, password: '' });
    const save = async () => {
        try { await ax.patch(`/candidates/${cand.id}`, f); toast.success('Saved'); onClose(); } catch (e) { err(e); }
    };
    return (<Modal title={`Edit · ${cand.name}`} onClose={onClose}>
        <Field label="Name"><input className={inp} data-testid="edit-name" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Job Role"><input className={inp} data-testid="edit-job-role" value={f.job_role} onChange={e => setF({ ...f, job_role: e.target.value })} placeholder="Must match a Hiring Website job role (optional)" /></Field>
        <Field label="Email"><input className={inp} value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Phone"><input className={inp} value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></Field>
        <Field label="Test Date (IST)"><input type="date" className={inp} data-testid="edit-test-date" value={f.test_date} onChange={e => setF({ ...f, test_date: e.target.value })} /></Field>
        <Field label="Use Phone as Password"><select className={inp} data-testid="edit-use-phone" value={f.use_phone_as_password ? 'yes' : f.use_phone_as_password === false ? 'no' : 'default'} onChange={e => setF({ ...f, use_phone_as_password: e.target.value === 'yes' ? true : e.target.value === 'no' ? false : null })}>
            <option value="default">Campaign default</option><option value="yes">Yes — phone</option><option value="no">No — separate password</option></select></Field>
        <Field label="Reset Password (optional)"><input className={inp} data-testid="edit-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} placeholder="Leave blank to keep current" /></Field>
        <button onClick={save} data-testid="save-edit" className="w-full py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium">Save Changes</button></Modal>);
}

function BulkCandidate({ cid, onClose }) {
    const [result, setResult] = useState(null);
    const [fileB64, setFileB64] = useState(null);
    const [fileName, setFileName] = useState('');
    const pick = (e) => {
        const file = e.target.files?.[0]; if (!file) return;
        setFileName(file.name);
        const reader = new FileReader();
        reader.onload = () => { setFileB64(reader.result); setResult(null); };
        reader.readAsDataURL(file);
    };
    const dl = (ext) => window.open(`${API}/api/assess/admin/candidates/sample.${ext}`, '_blank');
    const validate = async () => { try { const r = await ax.post('/candidates/import/validate', { filename: fileName, content_b64: fileB64 }); setResult({ ...r.data, phase: 'preview' }); } catch (e) { err(e); } };
    const confirm = async () => { try { const r = await ax.post('/candidates/import/confirm', { filename: fileName, content_b64: fileB64 }); toast.success(`Imported ${r.data.created}`); onClose(); } catch (e) { err(e); } };
    return (<Modal title="Bulk Upload Candidates" onClose={onClose} wide>
        <div className="flex gap-2 mb-3">
            <button onClick={() => dl('csv')} className="text-xs px-3 py-2 bg-zinc-800 rounded" data-testid="dl-sample-csv">Download Sample CSV</button>
            <button onClick={() => dl('xlsx')} className="text-xs px-3 py-2 bg-zinc-800 rounded" data-testid="dl-sample-xlsx">Download Sample Excel</button>
        </div>
        <p className="text-xs text-zinc-500 mb-2">Columns: name, email, phone, campaign_id, campaign_name, test_date, use_phone_as_password (YES/NO), password. Campaign name is matched case-insensitively.</p>
        <input type="file" accept=".csv,.xlsx" onChange={pick} data-testid="bulk-cand-file" className="text-xs text-zinc-400" />
        {fileB64 && !result && <button onClick={validate} className="w-full mt-3 py-2.5 bg-indigo-700 rounded font-medium" data-testid="bulk-cand-validate">Validate & Preview</button>}
        {result && <div className="mt-4 text-sm" data-testid="bulk-cand-preview">
            <div className="text-emerald-300 font-medium">Valid: {result.valid_count} · Errors: {result.error_count} · of {result.total_rows} rows</div>
            {result.valid.length > 0 && <div className="mt-2 max-h-40 overflow-y-auto border border-zinc-800 rounded">
                <table className="w-full text-xs"><thead><tr className="text-left text-zinc-400 border-b border-zinc-800"><th className="py-1 px-2">Row</th><th className="px-2">Name</th><th className="px-2">Email</th><th className="px-2">Campaign</th><th className="px-2">Date</th><th className="px-2">Login</th><th className="px-2">Password</th></tr></thead>
                <tbody>{result.valid.map((v, i) => (<tr key={i} className="border-b border-zinc-900"><td className="py-1 px-2 text-zinc-500">{v.row}</td><td className="px-2">{v.name}</td><td className="px-2 text-zinc-400">{v.email}</td><td className="px-2">{v.campaign_name}</td><td className="px-2">{v.test_date}</td><td className="px-2">{v.use_phone_as_password === true ? 'Phone' : v.use_phone_as_password === false ? 'Password' : 'Default'}</td><td className="px-2 text-zinc-500">{v.password_masked || '—'}</td></tr>))}</tbody></table></div>}
            {result.errors.length > 0 && <div className="mt-2 max-h-40 overflow-y-auto text-xs text-rose-300 space-y-1">{result.errors.map((e, i) => <div key={i}>Row {e.row}: {e.error}</div>)}</div>}
            {result.valid_count > 0 && <button onClick={confirm} className="w-full mt-3 py-2.5 bg-emerald-700 rounded font-medium text-white" data-testid="bulk-cand-confirm">Confirm Import ({result.valid_count})</button>}
        </div>}
    </Modal>);
}

function AuthorizeModal({ cid, cand, rounds, onClose }) {
    const [type, setType] = useState('repeat_same_campaign');
    const [roundId, setRoundId] = useState(rounds[0]?.id || '');
    const [targetCid, setTargetCid] = useState('');
    const [campaigns, setCampaigns] = useState([]);
    const [testDate, setTestDate] = useState('');
    const [reason, setReason] = useState('');
    const [busy, setBusy] = useState(false);
    useEffect(() => { ax.get('/campaigns').then(r => setCampaigns((r.data.campaigns || []).filter(c => c.id !== cid))).catch(() => {}); }, [cid]);
    const submit = async () => {
        if (!reason.trim()) { toast.error('A reason is required'); return; }
        if (type === 'round_retake' && !roundId) { toast.error('Select a round'); return; }
        if (type === 'different_campaign' && !targetCid) { toast.error('Select the target campaign'); return; }
        setBusy(true);
        try {
            const campaign_id = type === 'different_campaign' ? targetCid : cid;
            await ax.post('/authorizations', { type, campaign_id, candidate_id: cand.id, round_id: type === 'round_retake' ? roundId : null, test_date: testDate || null, reason });
            toast.success('Authorization recorded'); onClose();
        } catch (e) { err(e); } finally { setBusy(false); }
    };
    return (<Modal title={`Authorize · ${cand.name}`} onClose={onClose}>
        <p className="text-xs text-zinc-500 mb-4">All authorizations are recorded with your name, a timestamp and the reason. Previous attempts, scores and history are always preserved. Granting an authorization never starts the test automatically.</p>
        <Field label="Authorization Type"><select className={inp} data-testid="authz-type" value={type} onChange={e => setType(e.target.value)}>
            <option value="repeat_same_campaign">Another full participation — same campaign</option>
            <option value="different_campaign">Participate in a different campaign</option>
            <option value="round_retake">Retake one round (this participation)</option>
        </select></Field>
        {type === 'round_retake' && <Field label="Round"><select className={inp} data-testid="authz-round" value={roundId} onChange={e => setRoundId(e.target.value)}>
            {rounds.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}</select></Field>}
        {type === 'different_campaign' && <Field label="Target Campaign (candidate must already be assigned there)"><select className={inp} data-testid="authz-target-campaign" value={targetCid} onChange={e => setTargetCid(e.target.value)}>
            <option value="">Select campaign…</option>{campaigns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>}
        {type !== 'round_retake' && <Field label="New Assigned Test Date (IST) — optional, defaults to candidate's date"><input type="date" className={inp} data-testid="authz-date" value={testDate} onChange={e => setTestDate(e.target.value)} /></Field>}
        <Field label="Reason *"><textarea className={inp} rows={3} data-testid="authz-reason" value={reason} onChange={e => setReason(e.target.value)} placeholder="Why is this additional attempt/participation being granted?" /></Field>
        <button onClick={submit} disabled={busy} data-testid="authz-submit" className="w-full py-2.5 bg-amber-600 hover:bg-amber-500 rounded font-medium">{busy ? 'Saving…' : 'Record Authorization'}</button>
    </Modal>);
}

// ───────── Results (consolidated: one row per participation) ─────────
const OUTCOME = { shortlisted: 'text-emerald-400', completed: 'text-emerald-400', rejected: 'text-rose-400', in_progress: 'text-amber-400', not_started: 'text-zinc-500' };
function ResultsTab() {
    const [cid, setCid] = useState('');
    const [view, setView] = useState('results');
    return (
        <div>
            <div className="flex gap-3 mb-5 items-center flex-wrap">
                <CampaignPicker value={cid} onChange={setCid} testid="results-campaign-picker" />
                {cid && <div className="ml-auto flex gap-1 bg-zinc-900 border border-zinc-800 rounded-lg p-1">
                    <button onClick={() => setView('results')} data-testid="view-results" className={`px-3 py-1.5 rounded text-xs ${view === 'results' ? 'bg-indigo-700 text-white' : 'text-zinc-400'}`}>Consolidated Results</button>
                    <button onClick={() => setView('review')} data-testid="view-review" className={`px-3 py-1.5 rounded text-xs ${view === 'review' ? 'bg-indigo-700 text-white' : 'text-zinc-400'}`}>Review Queue</button>
                </div>}
            </div>
            {!cid ? <div className="text-center py-16 text-zinc-600">Pick a campaign to view results.</div> :
                view === 'results' ? <Consolidated cid={cid} /> : <ReviewQueue cid={cid} />}
        </div>
    );
}

function Consolidated({ cid }) {
    const [data, setData] = useState({ rounds: [], rows: [], total: 0 });
    const [qInput, setQInput] = useState(''); const [q, setQ] = useState('');
    const [outcome, setOutcome] = useState(''); const [attended, setAttended] = useState('');
    const [dateFrom, setDateFrom] = useState(''); const [dateTo, setDateTo] = useState('');
    const [roundId, setRoundId] = useState(''); const [shortlisted, setShortlisted] = useState('');
    const [subReason, setSubReason] = useState('');
    const [sortBy, setSortBy] = useState('candidate_name'); const [sortDir, setSortDir] = useState('asc');
    const [page, setPage] = useState(1); const pageSize = 25;
    const [detail, setDetail] = useState(null);
    const [loading, setLoading] = useState(false);
    const reqRef = useRef(0);
    useEffect(() => { const t = setTimeout(() => { setPage(1); setQ(qInput); }, 350); return () => clearTimeout(t); }, [qInput]);
    useEffect(() => { setPage(1); }, [outcome, attended, dateFrom, dateTo, roundId, shortlisted, subReason]);
    const params = { q, outcome, attended, date_from: dateFrom, date_to: dateTo, round_id: roundId, shortlisted, submission_reason: subReason };
    const load = useCallback(async () => {
        const rid = ++reqRef.current; setLoading(true);
        try { const r = await ax.get(`/campaigns/${cid}/results-consolidated`, { params: { ...params, sort_by: sortBy, sort_dir: sortDir, page, page_size: pageSize } }); if (rid === reqRef.current) setData(r.data); } catch (e) { if (rid === reqRef.current) err(e); } finally { if (rid === reqRef.current) setLoading(false); }
    }, [cid, q, outcome, attended, dateFrom, dateTo, roundId, shortlisted, subReason, sortBy, sortDir, page]); // eslint-disable-line
    useEffect(() => { load(); }, [load]);
    const dl = (path) => { const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString(); window.open(`${API}/api/assess/admin/campaigns/${cid}/export/${path}${qs ? '?' + qs : ''}`, '_blank'); };
    const sort = (k) => { if (sortBy === k) setSortDir(d => d === 'asc' ? 'desc' : 'asc'); else { setSortBy(k); setSortDir('asc'); } };
    const clearAll = () => { setQInput(''); setQ(''); setOutcome(''); setAttended(''); setDateFrom(''); setDateTo(''); setRoundId(''); setShortlisted(''); setSubReason(''); };
    const hasF = q || outcome || attended || dateFrom || dateTo || roundId || shortlisted || subReason;
    const pages = Math.max(1, Math.ceil(data.total / pageSize));
    const REASONS = [['', 'Any reason'], ['SUBMITTED', 'Submitted'], ['TIME_EXPIRED', 'Time expired'], ['AUTO_SUBMITTED_SCREEN_INACTIVE', 'Inactivity']];
    const selCls = inp.replace('w-full', '') + ' w-40';
    return (
        <div>
            <div className="flex gap-2 mb-3 flex-wrap items-center" data-testid="results-filter-toolbar">
                <div className="relative"><MagnifyingGlass size={14} className="absolute left-2.5 top-2.5 text-zinc-500" /><input className={inp.replace('w-full', '') + ' pl-8 w-56'} placeholder="Search name / email / phone" value={qInput} data-testid="results-search" onChange={e => setQInput(e.target.value)} /></div>
                <select className={selCls} value={outcome} data-testid="results-outcome-filter" onChange={e => setOutcome(e.target.value)}>
                    <option value="">All outcomes</option><option value="shortlisted">Shortlisted</option><option value="completed">Completed</option><option value="rejected">Rejected</option><option value="in_progress">In progress</option><option value="not_started">Not started</option></select>
                <select className={selCls} value={attended} data-testid="results-status-filter" onChange={e => setAttended(e.target.value)}>
                    <option value="">Any status</option><option value="attended">Attended</option><option value="not_attended">Not attended</option><option value="in_progress">In progress</option><option value="completed">Completed</option></select>
                <select className={selCls} value={roundId} data-testid="results-round-filter" onChange={e => setRoundId(e.target.value)}>
                    <option value="">All rounds</option>{data.rounds.map(rd => <option key={rd.id} value={rd.id}>{rd.name}</option>)}</select>
                <select className={selCls} value={shortlisted} data-testid="results-shortlist-filter" onChange={e => setShortlisted(e.target.value)}>
                    <option value="">Any decision</option><option value="true">Shortlisted</option><option value="false">Rejected</option></select>
                <select className={selCls} value={subReason} data-testid="results-reason-filter" onChange={e => setSubReason(e.target.value)}>
                    {REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <label className="text-xs text-zinc-500 flex items-center gap-1">From <input type="date" className={inp.replace('w-full', '') + ' w-36'} value={dateFrom} data-testid="results-date-from" onChange={e => setDateFrom(e.target.value)} /></label>
                <label className="text-xs text-zinc-500 flex items-center gap-1">To <input type="date" className={inp.replace('w-full', '') + ' w-36'} value={dateTo} data-testid="results-date-to" onChange={e => setDateTo(e.target.value)} /></label>
                {hasF && <button onClick={clearAll} data-testid="results-clear-filters" className="text-xs px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded">Clear Filters</button>}
            </div>
            <div className="flex gap-2 mb-4 flex-wrap items-center">
                <span className="text-xs text-zinc-500">{data.total} participation(s)</span>
                {loading && <span className="text-xs text-indigo-400" data-testid="results-loading">Loading…</span>}
                <div className="ml-auto flex gap-2">
                    <button onClick={() => dl('consolidated.xlsx')} data-testid="export-xlsx" className="flex items-center gap-1.5 px-3 py-2 bg-emerald-700 hover:bg-emerald-600 rounded text-sm"><DownloadSimple size={15} /> Consolidated XLSX</button>
                    <button onClick={() => dl('consolidated.csv')} data-testid="export-consolidated-csv" className="flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm"><DownloadSimple size={15} /> CSV</button>
                    <button onClick={() => dl('answers.csv')} data-testid="export-answers" className="flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm"><DownloadSimple size={15} /> Answers</button>
                </div>
            </div>
            {data.rows.length === 0 ? <div className="text-center py-16 text-zinc-600" data-testid="results-empty">No participations match these filters.</div> : (
                <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="consolidated-table">
                    <thead><tr className="text-left text-xs text-zinc-500 border-b border-zinc-800">
                        <th className="py-2 pr-3 cursor-pointer" onClick={() => sort('candidate_name')}>Candidate</th>
                        <th className="pr-3 cursor-pointer" onClick={() => sort('participation_number')}>Part.</th>
                        <th className="pr-3 cursor-pointer" onClick={() => sort('test_date')}>Test Date</th>
                        {data.rounds.map(rd => <th key={rd.id} className="pr-3">{rd.name}</th>)}
                        <th className="pr-3 cursor-pointer" onClick={() => sort('outcome')}>Final Decision</th><th></th></tr></thead>
                    <tbody>{data.rows.map(r => (<tr key={r.participation_id} className="border-b border-zinc-900" data-testid={`crow-${r.participation_id}`}>
                        <td className="py-2.5 pr-3"><div>{r.candidate_name}</div><div className="text-xs text-zinc-500">{r.candidate_email}</div></td>
                        <td className="pr-3">#{r.participation_number}</td>
                        <td className="pr-3 text-xs text-zinc-400">{r.test_date || '—'}</td>
                        {data.rounds.map(rd => { const cell = (r.rounds || {})[rd.id]; return (<td key={rd.id} className="pr-3 text-xs">{cell ? <span><b className="text-zinc-200">{cell.score}/{cell.max_score}</b> {cell.final_decision === 'shortlisted' ? <span className="text-emerald-400">✓</span> : cell.final_decision === 'rejected' ? <span className="text-rose-400">✗</span> : ''}{cell.overridden && <span className="ml-1 text-[9px] text-amber-400" title={cell.decision_reason || ''}>⚑</span>}</span> : <span className="text-zinc-600">—</span>}</td>); })}
                        <td className={`pr-3 text-xs font-medium ${OUTCOME[r.final_outcome] || ''}`}>{r.final_outcome}{r.has_override && <span className="ml-1 text-[9px] text-amber-400 font-semibold" data-testid={`override-badge-${r.participation_id}`}>· Admin Decision</span>}</td>
                        <td className="text-right"><button onClick={() => setDetail(r)} data-testid={`full-result-${r.participation_id}`} className="text-xs px-2.5 py-1 bg-indigo-700 hover:bg-indigo-600 rounded text-white">View Full Result</button></td></tr>))}</tbody>
                </table></div>)}
            {pages > 1 && <div className="flex items-center gap-3 justify-end mt-4 text-sm">
                <button disabled={page <= 1} onClick={() => setPage(p => p - 1)} className="px-3 py-1.5 bg-zinc-800 rounded disabled:opacity-40">Prev</button>
                <span className="text-zinc-500">Page {page} / {pages}</span>
                <button disabled={page >= pages} onClick={() => setPage(p => p + 1)} className="px-3 py-1.5 bg-zinc-800 rounded disabled:opacity-40">Next</button></div>}
            {detail && <FullResult cid={cid} row={detail} onClose={() => { setDetail(null); load(); }} />}
        </div>
    );
}

function DecisionBox({ cid, candId, pid, round, onDone }) {
    const [open, setOpen] = useState(false);
    const [decision, setDecision] = useState('shortlisted');
    const [reason, setReason] = useState('');
    const [busy, setBusy] = useState(false);
    const submit = async () => {
        if (!reason.trim()) { toast.error('A reason is required'); return; }
        setBusy(true);
        try {
            const r = await ax.post('/decisions', { campaign_id: cid, candidate_id: candId, participation_id: pid, round_id: round.round_id, decision, reason });
            toast.success(`Final decision: ${decision}`);
            if (r.data.progression_conflict) toast.message('Note: a later round was already attempted — flagged for review.');
            setOpen(false); setReason(''); onDone();
        } catch (e) { err(e); } finally { setBusy(false); }
    };
    const hist = round.decision_history || [];
    return (<div className="mt-2 border-t border-zinc-800 pt-2">
        <div className="flex items-center gap-3 flex-wrap text-xs">
            <span className="text-zinc-500">Automatic: <b className={round.automatic_result === 'shortlisted' ? 'text-emerald-400' : round.automatic_result === 'rejected' ? 'text-rose-400' : 'text-zinc-400'}>{round.automatic_result || 'pending'}</b></span>
            <span className="text-zinc-500">Final: <b className={round.final_decision === 'shortlisted' ? 'text-emerald-400' : round.final_decision === 'rejected' ? 'text-rose-400' : 'text-zinc-400'} data-testid={`final-decision-${round.round_id}`}>{round.final_decision || 'pending'}</b>{round.overridden && <span className="ml-1 text-amber-400">(Admin override)</span>}</span>
            {!open && <button onClick={() => setOpen(true)} data-testid={`decide-${round.round_id}`} className="ml-auto text-xs px-2.5 py-1 bg-amber-600 hover:bg-amber-500 rounded text-white inline-flex items-center gap-1"><ShieldCheck size={12} /> Change Final Decision</button>}
        </div>
        {open && <div className="mt-2 bg-zinc-900 border border-amber-800 rounded p-3">
            <p className="text-[11px] text-zinc-500 mb-2">This changes only the recruitment decision — the automatic score is never altered. A reason is mandatory and the change is audited.</p>
            <div className="flex gap-2 mb-2">
                <select className={inp.replace('w-full', '') + ' w-44'} value={decision} data-testid={`decision-select-${round.round_id}`} onChange={e => setDecision(e.target.value)}>
                    <option value="shortlisted">Shortlist Candidate</option><option value="rejected">Reject Candidate</option></select>
            </div>
            <textarea className={inp} rows={2} placeholder="Mandatory reason…" value={reason} data-testid={`decision-reason-${round.round_id}`} onChange={e => setReason(e.target.value)} />
            <div className="flex gap-2 mt-2">
                <button onClick={submit} disabled={busy} data-testid={`decision-submit-${round.round_id}`} className="text-xs px-3 py-1.5 bg-amber-600 hover:bg-amber-500 rounded text-white">{busy ? 'Saving…' : 'Confirm Decision'}</button>
                <button onClick={() => setOpen(false)} className="text-xs px-3 py-1.5 bg-zinc-800 rounded">Cancel</button>
            </div>
        </div>}
        {hist.length > 0 && <div className="mt-2 text-[11px] text-zinc-500" data-testid={`decision-history-${round.round_id}`}>
            <span className="text-zinc-400">Decision history:</span>
            {hist.map((h, i) => <div key={i} className="ml-2">· {h.created_at} — <b className="text-zinc-300">{h.decision}</b> by {h.admin} (was {h.previous_effective || 'auto'}): {h.reason}</div>)}
        </div>}
    </div>);
}

function AttemptBlock({ a }) {
    const [show, setShow] = useState(false);
    return (<div className="mt-2 bg-zinc-950 border border-zinc-800 rounded p-2.5" data-testid={`attempt-${a.attempt_id}`}>
        <div className="flex items-center gap-3 flex-wrap text-xs">
            <span className="font-medium text-zinc-200">Attempt #{a.attempt_number}</span>
            <span className="text-zinc-500">{a.status}</span>
            <span className="text-zinc-400">{a.score}/{a.max_score} ({a.percentage}%)</span>
            <span className="text-emerald-400">✓{a.correct}</span><span className="text-rose-400">✗{a.incorrect}</span><span className="text-zinc-500">∅{a.unanswered}</span>
            <span className="text-zinc-500">{a.started_at} → {a.submitted_at || '—'}</span>
            <span className="text-zinc-500">{a.time_taken_sec != null ? `${a.time_taken_sec}s` : '—'} taken · {a.remaining_sec != null ? `${a.remaining_sec}s` : '—'} left</span>
            {a.submission_reason && <span className="text-zinc-500">· {a.submission_reason}</span>}
            <button onClick={() => setShow(s => !s)} data-testid={`review-toggle-${a.attempt_id}`} className="ml-auto text-indigo-400">{show ? 'Hide' : 'Review'} answers</button>
        </div>
        {a.retake_authorization && <div className="text-[11px] text-amber-300 mt-1">Retake authorized by {a.retake_authorization.admin}: {a.retake_authorization.reason}</div>}
        {a.incidents?.length > 0 && <div className="mt-1 text-[11px] text-amber-200">Activity: {a.incidents.map((i, k) => `${i.event_type} (${i.duration_seconds}s→${i.outcome})`).join(', ')}</div>}
        {show && <div className="mt-2 space-y-1.5" data-testid={`attempt-questions-${a.attempt_id}`}>{a.questions.map(qq => (<div key={qq.q_id} className="bg-zinc-900 border border-zinc-800 rounded p-2 text-xs">
            <div className="flex gap-2"><span className="text-zinc-500">{qq.number}.</span><span className="flex-1">{qq.text}{qq.category ? <span className="ml-2 text-[10px] text-zinc-600">[{qq.category}]</span> : ''}</span><span className={`font-semibold ${qq.awarded ? 'text-emerald-400' : 'text-rose-400'}`}>{qq.awarded}/1</span></div>
            {qq.image_url && <img src={qq.image_url.startsWith('http') ? qq.image_url : `${API}${qq.image_url}`} alt="" className="mt-1 max-h-28 rounded border border-zinc-800" />}
            <div className="text-zinc-500 mt-1 ml-5">{qq.type === 'mcq' ? <>Candidate: {qq.candidate_selected_option_id || '—'} · Correct: {qq.correct_option_id}</> : <>Candidate: "{qq.candidate_text ?? '—'}" · Correct: "{qq.correct_answer}"</>}</div>
        </div>))}</div>}
    </div>);
}

function FullResult({ cid, row, onClose }) {
    const [d, setD] = useState(null);
    const [authz, setAuthz] = useState(false);
    const load = useCallback(async () => {
        try { const r = await ax.get(`/campaigns/${cid}/full-result`, { params: { candidate_id: row.candidate_id, participation_number: row.participation_number } }); setD(r.data); } catch (e) { err(e); }
    }, [cid, row]); // eslint-disable-line
    useEffect(() => { load(); }, [load]);
    if (!d) return (<Modal title="Full Result" onClose={onClose} wide><div className="py-10 text-center text-zinc-500" data-testid="full-result-loading">Loading…</div></Modal>);
    const authRounds = (d.rounds || []).map(r => ({ id: r.round_id, name: r.round_name }));
    return (<Modal title={`Full Result · ${d.candidate.name} · Participation #${d.participation_number}`} onClose={onClose} wide>
        <div className="text-xs text-zinc-400 grid grid-cols-2 gap-2 mb-4" data-testid="full-result-header">
            <span>Email: <b className="text-zinc-200">{d.candidate.email}</b></span>
            <span>Phone: <b className="text-zinc-200">{d.candidate.phone || '—'}</b></span>
            <span>Campaign: <b className="text-zinc-200">{d.campaign.name}</b></span>
            <span>Test Date (IST): <b className="text-zinc-200">{d.test_date || '—'}</b></span>
            <span>Started: {d.started_at || '—'}</span>
            <span>Outcome: <b className={OUTCOME[d.final_outcome]}>{d.final_outcome}</b></span>
            {d.authorized_by && <span className="col-span-2 text-amber-300">Authorized by {d.authorized_by}: {d.authorization_reason}</span>}
        </div>
        <div className="flex justify-end mb-3">
            <button onClick={() => setAuthz(true)} data-testid="full-allow-retake" className="text-xs px-3 py-1.5 bg-amber-600 hover:bg-amber-500 rounded text-white inline-flex items-center gap-1"><ShieldCheck size={13} /> Allow Another Test / Retake</button>
        </div>
        <div className="space-y-3" data-testid="full-result-rounds">
            {d.rounds.map(rd => (
                <div key={rd.round_id} className="bg-zinc-900 border border-zinc-800 rounded-lg p-3" data-testid={`fr-round-${rd.round_id}`}>
                    <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-medium text-sm">{rd.round_number}. {rd.round_name}</span>
                        <span className="text-xs text-zinc-500">{rd.status} · {rd.duration_minutes}min · cutoff {rd.shortlist_threshold}</span>
                    </div>
                    {rd.attempts.length === 0 ? <div className="text-xs text-zinc-600 mt-1">Not attempted</div> : rd.attempts.map(a => <AttemptBlock key={a.attempt_id} a={a} />)}
                    <DecisionBox cid={cid} candId={d.candidate.id} pid={d.participation_id} round={rd} onDone={load} />
                </div>))}
        </div>
        <RecordingsPanel cid={cid} candidateId={d.candidate.id} participationNumber={d.participation_number} />
        {authz && <AuthorizeModal cid={cid} cand={{ id: d.candidate.id, name: d.candidate.name }} rounds={authRounds} onClose={() => { setAuthz(false); load(); }} />}
    </Modal>);
}

// ── Synchronized dual-video admin viewer (screen + camera/mic) ──
function SyncPlayer({ group, fetchBlob, onDownload, onClose }) {
    const scrRec = group.recordings.screen, camRec = group.recordings.camera;
    const playable = (r) => r && r.chunks > 0 && (r.status === 'COMPLETE' || r.status === 'PARTIAL');
    const scrOk = playable(scrRec), camOk = playable(camRec);
    const [loading, setLoading] = useState(true);
    const [err, setErr] = useState('');
    const [scrUrl, setScrUrl] = useState(null);
    const [camUrl, setCamUrl] = useState(null);
    const [playing, setPlaying] = useState(false);
    const [S, setSforUI] = useState(0);        // shared session-relative time (s)
    const [total, setTotal] = useState(0);
    const [vol, setVol] = useState(1);
    const [muted, setMuted] = useState(false);
    const scrRef = useRef(null), camRef = useRef(null), boxRef = useRef(null);
    const sRef = useRef(0), lastTs = useRef(0), raf = useRef(0), playRef = useRef(false);

    // session-relative offsets (s) from the earliest capture start
    const starts = [scrOk && scrRec.capture_start_ms, camOk && camRec.capture_start_ms].filter(Boolean);
    const sessionStart = starts.length ? Math.min(...starts) : 0;
    const offScr = scrOk && scrRec.capture_start_ms ? (scrRec.capture_start_ms - sessionStart) / 1000 : 0;
    const offCam = camOk && camRec.capture_start_ms ? (camRec.capture_start_ms - sessionStart) / 1000 : 0;

    useEffect(() => {
        let dead = false; const urls = [];
        (async () => {
            try {
                if (scrOk) { const b = await fetchBlob(scrRec.id, 'play'); const u = URL.createObjectURL(b); urls.push(u); if (!dead) setScrUrl(u); }
                if (camOk) { const b = await fetchBlob(camRec.id, 'play'); const u = URL.createObjectURL(b); urls.push(u); if (!dead) setCamUrl(u); }
            } catch (e) { if (!dead) setErr('Could not load recording media.'); }
            finally { if (!dead) setLoading(false); }
        })();
        return () => { dead = true; cancelAnimationFrame(raf.current); urls.forEach(u => URL.revokeObjectURL(u)); };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const dur = (ref, off) => (ref.current && isFinite(ref.current.duration) ? off + ref.current.duration : 0);
    const recompute = () => setTotal(Math.max(dur(scrRef, offScr), dur(camRef, offCam), 0));

    // Chrome MediaRecorder WebM has no Duration element -> video.duration === Infinity.
    // Force the browser to compute it (seek to the end, wait for durationchange), then reset.
    const primeDuration = (e) => {
        const v = e.target;
        if (v && (v.duration === Infinity || isNaN(v.duration))) {
            const onDC = () => {
                if (isFinite(v.duration)) {
                    v.removeEventListener('durationchange', onDC);
                    try { v.currentTime = 0; } catch {}
                    recompute();
                }
            };
            v.addEventListener('durationchange', onDC);
            try { v.currentTime = 1e101; } catch {}
        } else {
            recompute();
        }
    };

    // drive both videos from one shared clock; nudge only on meaningful drift (no stutter)
    const apply = (s) => {
        [[scrRef, offScr, true], [camRef, offCam, false]].forEach(([ref, off, alwaysMute]) => {
            const v = ref.current; if (!v || !isFinite(v.duration)) return;
            const t = s - off;
            if (t < -0.05 || t > v.duration + 0.05) { if (!v.paused) v.pause(); }
            else {
                if (Math.abs(v.currentTime - t) > 0.3) { try { v.currentTime = Math.max(0, Math.min(t, v.duration)); } catch {} }
                if (playRef.current && v.paused) { v.play().catch(() => {}); }
            }
            v.muted = alwaysMute ? true : muted;   // screen always muted; camera carries audio
            if (!alwaysMute) v.volume = vol;
        });
    };
    const tick = (ts) => {
        if (playRef.current) {
            if (!lastTs.current) lastTs.current = ts;
            sRef.current = Math.min(sRef.current + (ts - lastTs.current) / 1000, total || sRef.current + 0.016);
            lastTs.current = ts;
            setSforUI(sRef.current); apply(sRef.current);
            if (total && sRef.current >= total) { pauseBoth(); }
        }
        raf.current = requestAnimationFrame(tick);
    };
    useEffect(() => { raf.current = requestAnimationFrame(tick); return () => cancelAnimationFrame(raf.current); });

    const playBoth = () => { if (!total) recompute(); lastTs.current = 0; playRef.current = true; setPlaying(true); apply(sRef.current); };
    const pauseBoth = () => { playRef.current = false; setPlaying(false); [scrRef, camRef].forEach(r => r.current && r.current.pause()); };
    const seek = (s) => { sRef.current = Math.max(0, Math.min(s, total)); lastTs.current = 0; setSforUI(sRef.current); apply(sRef.current); };
    const restart = () => { seek(0); playBoth(); };
    const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
    const fullscreen = () => { const el = boxRef.current; if (!document.fullscreenElement) el?.requestFullscreen?.(); else document.exitFullscreen?.(); };
    const close = () => { pauseBoth(); cancelAnimationFrame(raf.current); onClose(); };

    const scrWaiting = S < offScr - 0.05, camWaiting = S < offCam - 0.05;

    return (
        <div className="fixed inset-0 z-[70] bg-black/90 flex items-center justify-center p-4" data-testid="sync-player" onClick={close}>
            <div ref={boxRef} className="bg-zinc-950 border border-zinc-800 rounded-xl p-4 w-full max-w-6xl" onClick={e => e.stopPropagation()}>
                <div className="flex items-center justify-between mb-3">
                    <div className="text-sm font-semibold text-zinc-100">{group.round_name ? `${group.round_name} · ` : ''}Attempt #{group.attempt_number || 1} — Synchronized Recordings</div>
                    <button onClick={close} data-testid="sync-close" className="text-zinc-400 hover:text-zinc-100 text-sm">✕ Close</button>
                </div>
                {loading ? <div className="py-20 text-center text-sm text-zinc-400" data-testid="sync-loading">Preparing synchronized playback…</div>
                    : err ? <div className="py-20 text-center text-sm text-rose-400">{err}</div>
                        : <>
                            {(!scrOk || !camOk) && <div className="mb-2 text-[11px] text-amber-300" data-testid="sync-missing-notice">{!scrOk ? 'Screen recording unavailable — ' : ''}{!camOk ? 'Camera recording unavailable — ' : ''}showing the available recording only.</div>}
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                <div className="relative bg-black rounded overflow-hidden">
                                    <div className="absolute top-1 left-2 text-[10px] text-zinc-300 bg-black/50 px-1.5 rounded z-10">Screen</div>
                                    {scrUrl ? <video ref={scrRef} src={scrUrl} onLoadedMetadata={primeDuration} muted playsInline className="w-full aspect-video bg-black" data-testid="sync-screen-video" />
                                        : <div className="w-full aspect-video flex items-center justify-center text-xs text-zinc-500">No screen recording</div>}
                                    {scrUrl && scrWaiting && <div className="absolute inset-0 flex items-center justify-center bg-black/70 text-[11px] text-zinc-300">Screen footage not available yet</div>}
                                </div>
                                <div className="relative bg-black rounded overflow-hidden">
                                    <div className="absolute top-1 left-2 text-[10px] text-zinc-300 bg-black/50 px-1.5 rounded z-10">Camera + Mic</div>
                                    {camUrl ? <video ref={camRef} src={camUrl} onLoadedMetadata={primeDuration} playsInline className="w-full aspect-video bg-black" data-testid="sync-camera-video" />
                                        : <div className="w-full aspect-video flex items-center justify-center text-xs text-zinc-500">No camera recording</div>}
                                    {camUrl && camWaiting && <div className="absolute inset-0 flex items-center justify-center bg-black/70 text-[11px] text-zinc-300">Camera footage not available yet</div>}
                                </div>
                            </div>
                            <div className="mt-3 flex items-center gap-2 flex-wrap">
                                {!playing ? <button onClick={playBoth} data-testid="sync-play" className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs font-medium">Play Both</button>
                                    : <button onClick={pauseBoth} data-testid="sync-pause" className="px-4 py-1.5 bg-zinc-700 hover:bg-zinc-600 text-white rounded text-xs font-medium">Pause Both</button>}
                                <button onClick={restart} data-testid="sync-restart" className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 rounded text-xs">Restart</button>
                                <span className="text-[11px] text-zinc-400 tabular-nums w-24 text-center">{fmt(S)} / {fmt(total)}</span>
                                <input type="range" min={0} max={total || 0} step={0.1} value={S} onChange={e => seek(parseFloat(e.target.value))} data-testid="sync-seek" className="flex-1 min-w-[140px] accent-indigo-500" />
                                <button onClick={() => setMuted(m => !m)} data-testid="sync-mute" className="px-2 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 rounded text-xs">{muted ? '🔇' : '🔊'}</button>
                                <input type="range" min={0} max={1} step={0.05} value={vol} onChange={e => { setVol(parseFloat(e.target.value)); if (camRef.current) camRef.current.volume = parseFloat(e.target.value); }} data-testid="sync-volume" className="w-20 accent-indigo-500" />
                                <button onClick={fullscreen} data-testid="sync-fullscreen" className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 rounded text-xs">Fullscreen</button>
                            </div>
                            <div className="mt-2 flex gap-3 text-[11px]">
                                {scrOk && <button onClick={() => onDownload(scrRec.id, `screen_attempt${group.attempt_number || 1}`)} className="text-indigo-400 hover:underline" data-testid="sync-dl-screen">Download Screen Recording</button>}
                                {camOk && <button onClick={() => onDownload(camRec.id, `camera_attempt${group.attempt_number || 1}`)} className="text-indigo-400 hover:underline" data-testid="sync-dl-camera">Download Camera + Microphone Recording</button>}
                            </div>
                        </>}
            </div>
        </div>
    );
}

function RecordingsPanel({ cid, candidateId, participationNumber }) {
    const [data, setData] = useState(null);
    const [player, setPlayer] = useState(null);   // { url, title }
    const [sync, setSync] = useState(null);        // attempt group for the dual-video viewer
    const [busy, setBusy] = useState(false);
    const load = useCallback(() => ax.get(`/campaigns/${cid}/recordings`, { params: { candidate_id: candidateId, participation_number: participationNumber } }).then(r => setData(r.data)).catch(() => setData({ attempts: [], incidents: [] })), [cid, candidateId, participationNumber]);
    useEffect(() => { load(); }, [load]);

    const fetchBlob = async (rid, action) => {
        const ep = action === 'download' ? 'file' : 'stream';
        const resp = await fetch(`${API}/api/assess/admin/recordings/${rid}/${ep}`, { credentials: 'include' });
        if (!resp.ok) throw new Error(String(resp.status));
        return await resp.blob();
    };
    const play = async (rid, title) => {
        setBusy(true);
        try { const b = await fetchBlob(rid, 'play'); setPlayer({ url: URL.createObjectURL(b), title }); }
        catch (e) { toast.error(e.message === '410' ? 'Recording no longer available' : 'Recording unavailable'); }
        finally { setBusy(false); }
    };
    const download = async (rid, title) => {
        setBusy(true);
        try { const b = await fetchBlob(rid, 'download'); const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = `${title}.webm`; document.body.appendChild(a); a.click(); a.remove(); }
        catch (e) { toast.error('Download unavailable'); }
        finally { setBusy(false); }
    };
    if (!data) return <div className="mt-4 text-xs text-zinc-500" data-testid="recordings-loading">Loading recordings…</div>;
    const fmtDur = (ms) => { if (!ms) return '—'; const s = Math.round(ms / 1000); return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`; };
    const Rec = ({ r, title }) => !r ? <span className="text-zinc-600 text-xs">—</span> : (
        <div className="text-xs" data-testid={`rec-${r.id}`}>
            <span className={`font-medium ${r.status === 'COMPLETE' ? 'text-emerald-400' : r.status === 'FAILED' ? 'text-rose-400' : r.status === 'PARTIAL' ? 'text-amber-400' : 'text-sky-400'}`} data-testid={`rec-status-${r.id}`}>{r.status}</span>
            <span className="text-zinc-500"> · {fmtDur(r.duration_ms)} · {(r.size_bytes / 1024 / 1024).toFixed(2)}MB · {(r.verified_chunks ?? r.chunks)}/{r.chunks} seg{r.audio_present ? ' · 🎤 audio' : ''}</span>
            {(r.chunks > 0 && (r.status === 'COMPLETE' || r.status === 'PARTIAL')) && <span className="ml-2"><button onClick={() => play(r.id, title)} disabled={busy} data-testid={`play-${r.id}`} className="text-indigo-400 mr-2 disabled:opacity-40">Play</button><button onClick={() => download(r.id, title)} disabled={busy} data-testid={`download-${r.id}`} className="text-indigo-400 disabled:opacity-40">Download</button></span>}
            {r.status === 'PARTIAL' && <span className="text-amber-500 ml-1" title="Some segments are missing">(partial)</span>}
            {r.retention_deadline && <span className="text-zinc-600 ml-2">exp {String(r.retention_deadline).slice(0, 10)}</span>}
        </div>
    );
    return (<div className="mt-5 border-t border-zinc-800 pt-4" data-testid="recordings-panel">
        <div className="flex items-center justify-between mb-2">
            <h3 className="text-sm font-semibold text-zinc-200">Recordings</h3>
            <button onClick={load} data-testid="recordings-refresh" className="text-[11px] text-zinc-400 hover:text-zinc-200">Refresh</button>
        </div>
        {!data.attempts.length && <div className="text-xs text-zinc-500" data-testid="recordings-empty">No recordings for this participation.</div>}
        {data.attempts.map((at, i) => {
            const scr = at.recordings.screen, cam = at.recordings.camera;
            const playable = (r) => r && r.chunks > 0 && (r.status === 'COMPLETE' || r.status === 'PARTIAL');
            const canWatch = playable(scr) || playable(cam);
            return (<div key={i} className="bg-zinc-900 border border-zinc-800 rounded p-2.5 mb-2">
                <div className="flex items-center justify-between mb-1.5">
                    <div className="text-xs text-zinc-400">{at.round_name ? `${at.round_name} · ` : ''}{at.attempt_id ? `Attempt #${at.attempt_number || 1}` : 'Pre-test session'}</div>
                    {canWatch && <button onClick={() => setSync(at)} data-testid={`watch-both-${at.attempt_id || i}`} className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs font-medium">▶ Watch Both Recordings</button>}
                </div>
                <div className="grid grid-cols-2 gap-3">
                    <div><div className="text-[11px] text-zinc-500 mb-0.5">Screen</div><Rec r={scr} title={`screen_attempt${at.attempt_number || 1}`} /></div>
                    <div><div className="text-[11px] text-zinc-500 mb-0.5">Camera + Microphone</div><Rec r={cam} title={`camera_attempt${at.attempt_number || 1}`} /></div>
                </div>
            </div>);
        })}
        {data.incidents.length > 0 && <div className="text-[11px] text-amber-300" data-testid="rec-incidents">Capture incidents: {data.incidents.map((i, k) => `${i.track}${i.recovered ? ' (recovered)' : ''}`).join(', ')}</div>}
        {player && <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-6" data-testid="rec-player" onClick={() => { URL.revokeObjectURL(player.url); setPlayer(null); }}>
            <div className="bg-zinc-950 border border-zinc-800 rounded-lg p-3 max-w-3xl w-full" onClick={e => e.stopPropagation()}>
                <div className="flex items-center justify-between mb-2"><span className="text-xs text-zinc-400">{player.title}</span><button onClick={() => { URL.revokeObjectURL(player.url); setPlayer(null); }} data-testid="rec-player-close" className="text-zinc-400 hover:text-zinc-200 text-sm">Close</button></div>
                <video src={player.url} controls autoPlay className="w-full rounded" data-testid="rec-player-video" />
            </div>
        </div>}
        {sync && <SyncPlayer group={sync} fetchBlob={fetchBlob} onDownload={download} onClose={() => setSync(null)} />}
    </div>);
}

function ReviewQueue({ cid }) {
    const [items, setItems] = useState([]);
    const [resolved, setResolved] = useState(false);
    const load = useCallback(async () => { try { const r = await ax.get('/review-queue', { params: { campaign_id: cid, include_resolved: resolved } }); setItems(r.data.items || []); } catch (e) { err(e); } }, [cid, resolved]);
    useEffect(() => { load(); }, [load]);
    const resolve = async (id) => { try { await ax.post(`/review-queue/${id}/resolve`); toast.success('Resolved'); load(); } catch (e) { err(e); } };
    const KIND = { question_shortage: 'Question shortage', inactivity_auto_submit: 'Inactivity auto-submit', time_auto_submit: 'Time auto-submit', technical_interruption: 'Technical interruption', assessment_error: 'Assessment error' };
    return (
        <div data-testid="review-queue">
            <label className="flex items-center gap-2 text-xs text-zinc-400 mb-4"><input type="checkbox" checked={resolved} onChange={e => setResolved(e.target.checked)} /> Show resolved</label>
            {items.length === 0 ? <div className="text-center py-16 text-zinc-600">Nothing needs review. 🎉</div> : (
                <div className="space-y-2">{items.map(i => (<div key={i.id} className={`flex items-center gap-3 border rounded-lg px-4 py-3 ${i.severity === 'warning' ? 'border-amber-800 bg-amber-900/10' : 'border-zinc-800 bg-zinc-900'}`} data-testid={`review-${i.id}`}>
                    <ClipboardText size={18} className="text-amber-400 shrink-0" />
                    <div className="flex-1 min-w-0"><div className="text-sm">{KIND[i.kind] || i.kind}{i.candidate_name ? ` · ${i.candidate_name}` : ''}</div>
                        <div className="text-xs text-zinc-500">{i.detail}</div><div className="text-[10px] text-zinc-600 mt-0.5">{i.created_at}</div></div>
                    {!i.resolved ? <button onClick={() => resolve(i.id)} data-testid={`resolve-${i.id}`} className="text-xs px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 rounded inline-flex items-center gap-1"><CheckCircle size={13} /> Resolve</button>
                        : <span className="text-xs text-emerald-400">Resolved</span>}
                </div>))}</div>)}
        </div>
    );
}

