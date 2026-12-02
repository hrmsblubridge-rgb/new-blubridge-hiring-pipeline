import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import {
    ArrowLeft, Plus, X, Trash, PencilSimple, CheckCircle, Copy, DownloadSimple,
    ListChecks, Question, Users, TextT, ChartBar, Warning, ArrowCounterClockwise, Key,
} from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;
const ax = axios.create({ baseURL: `${API}/api/assess/admin`, withCredentials: true });
const err = (e, f) => toast.error(e.response?.data?.detail || f || 'Failed');

const TABS = [
    { k: 'rounds', label: 'Rounds', icon: ListChecks },
    { k: 'questions', label: 'Question Bank', icon: Question },
    { k: 'candidates', label: 'Candidates', icon: Users },
    { k: 'form', label: 'Form Builder', icon: TextT },
    { k: 'results', label: 'Results', icon: ChartBar },
    { k: 'incidents', label: 'Activity Incidents', icon: Warning },
    { k: 'retakes', label: 'Attempt Management', icon: ArrowCounterClockwise },
];

export default function CampaignDetail() {
    const { campaignId } = useParams();
    const navigate = useNavigate();
    const [camp, setCamp] = useState(null);
    const [tab, setTab] = useState('rounds');

    const loadCamp = useCallback(async () => {
        try { const r = await ax.get(`/campaigns/${campaignId}`); setCamp(r.data); }
        catch (e) { err(e, 'Failed to load campaign'); }
    }, [campaignId]);
    useEffect(() => { loadCamp(); }, [loadCamp]);

    const setStatus = async (status) => {
        try { await ax.post(`/campaigns/${campaignId}/status`, { status }); toast.success(`Campaign ${status}`); loadCamp(); }
        catch (e) { err(e); }
    };
    const copyLink = () => {
        const link = `${window.location.origin}/assessment/${campaignId}`;
        navigator.clipboard.writeText(link); toast.success('Candidate link copied');
    };

    if (!camp) return <div className="min-h-screen bg-[#0a0a0a] text-zinc-500 flex items-center justify-center">Loading…</div>;

    return (
        <div className="min-h-screen bg-[#0a0a0a] text-white" data-testid="campaign-detail">
            <header className="border-b border-zinc-800 px-8 py-5 flex items-center gap-4 flex-wrap">
                <button onClick={() => navigate('/assessments')} data-testid="back-btn" className="p-2 hover:bg-zinc-800 rounded"><ArrowLeft size={20} /></button>
                <div className="min-w-0">
                    <div className="flex items-center gap-3">
                        <h1 className="text-xl font-semibold tracking-tight truncate">{camp.name}</h1>
                        <span className="px-2 py-0.5 text-[10px] uppercase tracking-wide font-semibold rounded border border-zinc-700 bg-zinc-800" data-testid="campaign-status">{camp.status}</span>
                    </div>
                    <p className="text-xs text-zinc-500">{camp.job_role || 'No role'} · {camp.login_method} login</p>
                </div>
                <div className="ml-auto flex items-center gap-2">
                    <button onClick={copyLink} data-testid="copy-link-btn" className="flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm"><Copy size={15} /> Candidate Link</button>
                    {camp.status !== 'published' && <button onClick={() => setStatus('published')} data-testid="publish-campaign-btn" className="px-3 py-2 bg-emerald-700 hover:bg-emerald-600 rounded text-sm font-medium">Publish</button>}
                    {camp.status === 'published' && <button onClick={() => setStatus('paused')} data-testid="pause-campaign-btn" className="px-3 py-2 bg-amber-700 hover:bg-amber-600 rounded text-sm font-medium">Pause</button>}
                    {camp.status === 'paused' && <button onClick={() => setStatus('published')} className="px-3 py-2 bg-emerald-700 hover:bg-emerald-600 rounded text-sm font-medium">Resume</button>}
                    {['published', 'paused'].includes(camp.status) && <button onClick={() => setStatus('closed')} className="px-3 py-2 bg-rose-800 hover:bg-rose-700 rounded text-sm">Close</button>}
                </div>
            </header>

            <div className="border-b border-zinc-800 px-6 flex gap-1 overflow-x-auto">
                {TABS.map(t => (
                    <button key={t.k} onClick={() => setTab(t.k)} data-testid={`tab-${t.k}`}
                        className={`flex items-center gap-2 px-4 py-3 text-sm whitespace-nowrap border-b-2 transition-colors ${tab === t.k ? 'border-indigo-500 text-white' : 'border-transparent text-zinc-500 hover:text-zinc-300'}`}>
                        <t.icon size={16} weight="duotone" /> {t.label}
                    </button>
                ))}
            </div>

            <main className="max-w-6xl mx-auto px-6 py-8">
                {tab === 'rounds' && <RoundsTab campaignId={campaignId} rounds={camp.rounds} reload={loadCamp} />}
                {tab === 'questions' && <QuestionsTab campaignId={campaignId} />}
                {tab === 'candidates' && <CandidatesTab campaignId={campaignId} loginMethod={camp.login_method} />}
                {tab === 'form' && <FormTab camp={camp} reload={loadCamp} />}
                {tab === 'results' && <ResultsTab campaignId={campaignId} rounds={camp.rounds} />}
                {tab === 'incidents' && <IncidentsTab campaignId={campaignId} />}
                {tab === 'retakes' && <RetakesTab campaignId={campaignId} rounds={camp.rounds} />}
            </main>
            <style>{`.inp{width:100%;background:#18181b;border:1px solid #27272a;border-radius:6px;padding:8px 12px;font-size:14px;color:#fff;outline:none}.inp:focus{border-color:#6366f1}.btn-p{background:#4338ca;}.btn-p:hover{background:#4f46e5}`}</style>
        </div>
    );
}

function Field({ label, children }) {
    return (<label className="block"><span className="text-xs text-zinc-400 mb-1.5 block">{label}</span>{children}</label>);
}
function Modal({ title, onClose, children, wide }) {
    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" data-testid="modal">
            <div className={`bg-zinc-950 border border-zinc-800 rounded-lg w-full ${wide ? 'max-w-2xl' : 'max-w-md'} max-h-[90vh] overflow-y-auto p-6`}>
                <div className="flex items-center justify-between mb-5"><h3 className="text-lg font-semibold">{title}</h3>
                    <button onClick={onClose} className="p-1 hover:bg-zinc-800 rounded"><X size={18} /></button></div>
                {children}
            </div>
        </div>
    );
}

// ─────────────────────────── Rounds ───────────────────────────
const emptyRound = () => ({
    name: '', description: '', instructions: '', order: 1, duration_minutes: 30, max_questions: 10,
    category_quotas: [], shuffle_questions: true, shuffle_options: true, shortlist_threshold: 0,
    shortlist_message: 'Congratulations! You have been shortlisted for the next round.',
    not_shortlisted_message: 'Thank you for your participation.',
    has_next_round: false, next_round_id: null, activity_enforcement: true, inactivity_threshold_seconds: 5,
});

function RoundsTab({ campaignId, rounds, reload }) {
    const [editing, setEditing] = useState(null);
    const [cats, setCats] = useState([]);
    useEffect(() => { ax.get(`/campaigns/${campaignId}/categories`).then(r => setCats(r.data.categories || [])).catch(() => {}); }, [campaignId, editing]);

    const save = async (data) => {
        try {
            if (data.id) await ax.put(`/rounds/${data.id}`, data);
            else await ax.post(`/campaigns/${campaignId}/rounds`, data);
            toast.success('Round saved'); setEditing(null); reload();
        } catch (e) { err(e); }
    };
    const publish = async (id) => { try { await ax.post(`/rounds/${id}/publish`); toast.success('Round published'); reload(); } catch (e) { err(e); } };
    const del = async (id) => { try { await ax.delete(`/rounds/${id}`); toast.success('Round removed'); reload(); } catch (e) { err(e); } };

    return (
        <div>
            <div className="flex justify-between items-center mb-5">
                <p className="text-sm text-zinc-400">{rounds.length} round(s). Publish each round, then publish the campaign.</p>
                <button onClick={() => setEditing(emptyRound())} data-testid="add-round-btn" className="flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> Add Round</button>
            </div>
            {rounds.length === 0 ? <Empty label="No rounds yet." /> : (
                <div className="space-y-3" data-testid="rounds-list">
                    {rounds.map(r => (
                        <div key={r.id} className="bg-zinc-900 border border-zinc-800 rounded-lg px-5 py-4" data-testid={`round-${r.id}`}>
                            <div className="flex items-center gap-3 flex-wrap">
                                <span className="font-medium">#{r.order} · {r.name}</span>
                                <span className={`px-2 py-0.5 text-[10px] uppercase font-semibold rounded border ${r.status === 'published' ? 'bg-emerald-900/40 text-emerald-300 border-emerald-700' : 'bg-zinc-800 text-zinc-400 border-zinc-700'}`}>{r.status}</span>
                                <div className="ml-auto flex gap-2">
                                    {r.status !== 'published' && <button onClick={() => publish(r.id)} data-testid={`publish-round-${r.id}`} className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 rounded text-xs font-medium flex items-center gap-1"><CheckCircle size={14} /> Publish</button>}
                                    <button onClick={() => setEditing(r)} data-testid={`edit-round-${r.id}`} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded"><PencilSimple size={14} /></button>
                                    <button onClick={() => del(r.id)} className="p-2 text-zinc-500 hover:text-rose-400 hover:bg-zinc-800 rounded"><Trash size={14} /></button>
                                </div>
                            </div>
                            <div className="text-xs text-zinc-500 mt-2 flex gap-4 flex-wrap">
                                <span>{r.duration_minutes} min</span>
                                <span>{r.max_questions} questions</span>
                                <span>Pass ≥ {r.shortlist_threshold}</span>
                                <span>Activity: {r.activity_enforcement ? `on (${r.inactivity_threshold_seconds}s)` : 'off'}</span>
                                {r.category_quotas?.length > 0 && <span>Quotas: {r.category_quotas.map(q => `${q.category}×${q.count}`).join(', ')}</span>}
                            </div>
                        </div>
                    ))}
                </div>
            )}
            {editing && <RoundModal round={editing} cats={cats} rounds={rounds} onSave={save} onClose={() => setEditing(null)} />}
        </div>
    );
}

function RoundModal({ round, cats, rounds, onSave, onClose }) {
    const [f, setF] = useState(round);
    const up = (k, v) => setF({ ...f, [k]: v });
    const addQuota = () => up('category_quotas', [...(f.category_quotas || []), { category: cats[0]?.category || '', count: 1 }]);
    const setQuota = (i, k, v) => { const q = [...f.category_quotas]; q[i] = { ...q[i], [k]: k === 'count' ? parseInt(v || 0) : v }; up('category_quotas', q); };
    const rmQuota = (i) => up('category_quotas', f.category_quotas.filter((_, idx) => idx !== i));
    return (
        <Modal title={round.id ? 'Edit Round' : 'New Round'} onClose={onClose} wide>
            <div className="space-y-4" data-testid="round-form">
                <div className="grid grid-cols-2 gap-4">
                    <Field label="Round Name *"><input className="inp" data-testid="round-name" value={f.name} onChange={e => up('name', e.target.value)} /></Field>
                    <Field label="Order"><input type="number" className="inp" value={f.order} onChange={e => up('order', parseInt(e.target.value || 1))} /></Field>
                </div>
                <Field label="Instructions"><textarea className="inp" rows={2} value={f.instructions} onChange={e => up('instructions', e.target.value)} /></Field>
                <div className="grid grid-cols-3 gap-4">
                    <Field label="Duration (min)"><input type="number" className="inp" data-testid="round-duration" value={f.duration_minutes} onChange={e => up('duration_minutes', parseInt(e.target.value || 1))} /></Field>
                    <Field label="Max Questions"><input type="number" className="inp" data-testid="round-maxq" value={f.max_questions} onChange={e => up('max_questions', parseInt(e.target.value || 1))} /></Field>
                    <Field label="Shortlist Threshold"><input type="number" className="inp" data-testid="round-threshold" value={f.shortlist_threshold} onChange={e => up('shortlist_threshold', parseInt(e.target.value || 0))} /></Field>
                </div>
                <div className="border border-zinc-800 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-2">
                        <span className="text-xs text-zinc-400">Category Quotas (optional — must sum to Max Questions)</span>
                        <button onClick={addQuota} className="text-xs text-indigo-400 hover:text-indigo-300 flex items-center gap-1"><Plus size={12} /> Add</button>
                    </div>
                    {(f.category_quotas || []).map((q, i) => (
                        <div key={i} className="flex gap-2 mb-2">
                            <select className="inp flex-1" value={q.category} onChange={e => setQuota(i, 'category', e.target.value)}>
                                {cats.map(c => <option key={c.category} value={c.category}>{c.category} ({c.count} available)</option>)}
                            </select>
                            <input type="number" className="inp w-24" value={q.count} onChange={e => setQuota(i, 'count', e.target.value)} />
                            <button onClick={() => rmQuota(i)} className="p-2 text-zinc-500 hover:text-rose-400"><Trash size={14} /></button>
                        </div>
                    ))}
                    {(!f.category_quotas || f.category_quotas.length === 0) && <p className="text-xs text-zinc-600">No quotas — questions drawn from the whole bank.</p>}
                </div>
                <div className="grid grid-cols-2 gap-4">
                    <Toggle label="Shuffle Questions" v={f.shuffle_questions} on={v => up('shuffle_questions', v)} />
                    <Toggle label="Shuffle MCQ Options" v={f.shuffle_options} on={v => up('shuffle_options', v)} />
                    <Toggle label="Screen-Activity Enforcement" v={f.activity_enforcement} on={v => up('activity_enforcement', v)} testid="round-activity" />
                    <Field label="Inactivity Threshold (sec)"><input type="number" className="inp" data-testid="round-threshold-sec" value={f.inactivity_threshold_seconds} onChange={e => up('inactivity_threshold_seconds', parseInt(e.target.value || 5))} /></Field>
                </div>
                <Field label="Shortlisted Message"><textarea className="inp" rows={2} value={f.shortlist_message} onChange={e => up('shortlist_message', e.target.value)} /></Field>
                <Field label="Not-Shortlisted Message"><textarea className="inp" rows={2} value={f.not_shortlisted_message} onChange={e => up('not_shortlisted_message', e.target.value)} /></Field>
                <button onClick={() => onSave(f)} data-testid="save-round" className="w-full py-2.5 btn-p rounded font-medium">Save Round</button>
            </div>
        </Modal>
    );
}

function Toggle({ label, v, on, testid }) {
    return (
        <label className="flex items-center justify-between bg-zinc-900 border border-zinc-800 rounded px-3 py-2.5 cursor-pointer">
            <span className="text-sm text-zinc-300">{label}</span>
            <button type="button" onClick={() => on(!v)} data-testid={testid} className={`w-10 h-6 rounded-full transition-colors relative ${v ? 'bg-indigo-600' : 'bg-zinc-700'}`}>
                <span className={`absolute top-0.5 w-5 h-5 bg-white rounded-full transition-all ${v ? 'left-[18px]' : 'left-0.5'}`} />
            </button>
        </label>
    );
}

// ─────────────────────────── Questions ───────────────────────────
const emptyQ = (cid) => ({ campaign_id: cid, text: '', type: 'mcq', category: 'General', image_url: '',
    options: [{ id: 'a', text: '' }, { id: 'b', text: '' }, { id: 'c', text: '' }, { id: 'd', text: '' }],
    correct_option_id: 'a', correct_answer: '' });

function QuestionsTab({ campaignId }) {
    const [list, setList] = useState([]);
    const [filter, setFilter] = useState('');
    const [editing, setEditing] = useState(null);
    const [bulk, setBulk] = useState(false);
    const load = useCallback(async () => {
        try { const r = await ax.get('/questions', { params: { campaign_id: campaignId, category: filter } }); setList(r.data.questions || []); }
        catch (e) { err(e); }
    }, [campaignId, filter]);
    useEffect(() => { load(); }, [load]);
    const cats = [...new Set(list.map(q => q.category))];

    const save = async (data) => {
        try {
            if (data.id) await ax.put(`/questions/${data.id}`, data); else await ax.post('/questions', data);
            toast.success('Question saved'); setEditing(null); load();
        } catch (e) { err(e); }
    };
    const del = async (id) => { try { await ax.delete(`/questions/${id}`); toast.success('Archived'); load(); } catch (e) { err(e); } };

    return (
        <div>
            <div className="flex justify-between items-center mb-5 gap-3 flex-wrap">
                <input className="inp max-w-xs" placeholder="Filter by category…" value={filter} onChange={e => setFilter(e.target.value)} data-testid="q-filter" />
                <div className="flex gap-2">
                    <button onClick={() => setBulk(true)} className="flex items-center gap-2 px-4 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm">Bulk Import</button>
                    <button onClick={() => setEditing(emptyQ(campaignId))} data-testid="add-question-btn" className="flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> Add Question</button>
                </div>
            </div>
            <p className="text-xs text-zinc-500 mb-4">{list.length} active questions · Categories: {cats.join(', ') || '—'}</p>
            {list.length === 0 ? <Empty label="No questions yet." /> : (
                <div className="space-y-2" data-testid="questions-list">
                    {list.map(q => (
                        <div key={q.id} className="bg-zinc-900 border border-zinc-800 rounded-lg px-4 py-3 flex items-start gap-3" data-testid={`question-${q.id}`}>
                            <span className="text-[10px] uppercase font-semibold px-2 py-0.5 bg-zinc-800 rounded text-zinc-400 shrink-0 mt-0.5">{q.type}</span>
                            <div className="min-w-0 flex-1">
                                <p className="text-sm truncate">{q.text}</p>
                                <p className="text-xs text-zinc-500 mt-0.5">{q.category}{q.type === 'mcq' ? ` · ${q.options.length} options · correct: ${q.correct_option_id}` : ` · answer: ${q.correct_answer}`}</p>
                            </div>
                            <button onClick={() => setEditing(q)} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded"><PencilSimple size={14} /></button>
                            <button onClick={() => del(q.id)} className="p-2 text-zinc-500 hover:text-rose-400 hover:bg-zinc-800 rounded"><Trash size={14} /></button>
                        </div>
                    ))}
                </div>
            )}
            {editing && <QuestionModal q={editing} onSave={save} onClose={() => setEditing(null)} />}
            {bulk && <BulkQModal campaignId={campaignId} onClose={() => { setBulk(false); load(); }} />}
        </div>
    );
}

function QuestionModal({ q, onSave, onClose }) {
    const [f, setF] = useState(q);
    const up = (k, v) => setF({ ...f, [k]: v });
    const setOpt = (i, v) => { const o = [...f.options]; o[i] = { ...o[i], text: v }; up('options', o); };
    return (
        <Modal title={q.id ? 'Edit Question' : 'New Question'} onClose={onClose} wide>
            <div className="space-y-4" data-testid="question-form">
                <div className="grid grid-cols-2 gap-4">
                    <Field label="Type">
                        <select className="inp" data-testid="q-type" value={f.type} onChange={e => up('type', e.target.value)}>
                            <option value="mcq">MCQ (single answer)</option>
                            <option value="short_text">Short Text</option>
                            <option value="long_text">Long Text</option>
                            <option value="exact_text">Exact Text</option>
                            <option value="numeric">Numeric</option>
                        </select>
                    </Field>
                    <Field label="Category"><input className="inp" data-testid="q-category" value={f.category} onChange={e => up('category', e.target.value)} /></Field>
                </div>
                <Field label="Question Text *"><textarea className="inp" data-testid="q-text" rows={2} value={f.text} onChange={e => up('text', e.target.value)} /></Field>
                <Field label="Image URL (optional)"><input className="inp" value={f.image_url} onChange={e => up('image_url', e.target.value)} placeholder="https://… or data URL" /></Field>
                {f.image_url && <img src={f.image_url} alt="preview" className="max-h-32 rounded border border-zinc-800" />}
                {f.type === 'mcq' ? (
                    <div className="space-y-2">
                        <span className="text-xs text-zinc-400">Options — select the correct one</span>
                        {f.options.map((o, i) => (
                            <div key={o.id} className="flex items-center gap-2">
                                <input type="radio" name="correct" checked={f.correct_option_id === o.id} onChange={() => up('correct_option_id', o.id)} data-testid={`q-correct-${o.id}`} className="accent-indigo-500" />
                                <span className="text-xs text-zinc-500 w-4">{o.id}</span>
                                <input className="inp" data-testid={`q-option-${o.id}`} value={o.text} onChange={e => setOpt(i, e.target.value)} placeholder={`Option ${o.id}`} />
                            </div>
                        ))}
                    </div>
                ) : (
                    <Field label="Correct Answer (exact, case-sensitive) *"><input className="inp" data-testid="q-answer" value={f.correct_answer} onChange={e => up('correct_answer', e.target.value)} /></Field>
                )}
                <button onClick={() => onSave(f)} data-testid="save-question" className="w-full py-2.5 btn-p rounded font-medium">Save Question</button>
            </div>
        </Modal>
    );
}

function BulkQModal({ campaignId, onClose }) {
    const [text, setText] = useState('');
    const sample = `[
  {"text":"2+2=?","type":"mcq","category":"Aptitude","options":[{"id":"a","text":"3"},{"id":"b","text":"4"}],"correct_option_id":"b"},
  {"text":"Capital of France","type":"exact_text","category":"GK","correct_answer":"Paris"}
]`;
    const run = async () => {
        let rows;
        try { rows = JSON.parse(text); } catch { toast.error('Invalid JSON'); return; }
        try {
            const r = await ax.post('/questions/bulk-import', { campaign_id: campaignId, questions: rows });
            toast.success(`Imported ${r.data.created} questions${r.data.errors.length ? `, ${r.data.errors.length} errors` : ''}`);
            onClose();
        } catch (e) { err(e); }
    };
    return (
        <Modal title="Bulk Import Questions (JSON)" onClose={onClose} wide>
            <p className="text-xs text-zinc-500 mb-2">Paste a JSON array of questions.</p>
            <textarea className="inp font-mono text-xs" rows={10} value={text} onChange={e => setText(e.target.value)} placeholder={sample} data-testid="bulk-q-text" />
            <button onClick={run} className="w-full mt-4 py-2.5 btn-p rounded font-medium" data-testid="bulk-q-submit">Import</button>
        </Modal>
    );
}

// ─────────────────────────── Candidates ───────────────────────────
function CandidatesTab({ campaignId, loginMethod }) {
    const [list, setList] = useState([]);
    const [add, setAdd] = useState(false);
    const [bulk, setBulk] = useState(false);
    const [created, setCreated] = useState(null);
    const load = useCallback(async () => {
        try { const r = await ax.get(`/campaigns/${campaignId}/candidates`); setList(r.data.candidates || []); } catch (e) { err(e); }
    }, [campaignId]);
    useEffect(() => { load(); }, [load]);

    const reissue = async (id) => {
        try { const r = await ax.post(`/candidates/${id}/reissue-password`); setCreated({ temp_password: r.data.temp_password }); toast.success('Password reissued'); }
        catch (e) { err(e); }
    };

    return (
        <div>
            <div className="flex justify-between items-center mb-5 gap-3 flex-wrap">
                <p className="text-sm text-zinc-400">{list.length} candidate(s) · login: {loginMethod}</p>
                <div className="flex gap-2">
                    <button onClick={() => setBulk(true)} className="flex items-center gap-2 px-4 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm">Bulk Upload</button>
                    <button onClick={() => setAdd(true)} data-testid="add-candidate-btn" className="flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> Add Candidate</button>
                </div>
            </div>
            {list.length === 0 ? <Empty label="No candidates assigned." /> : (
                <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="candidates-table">
                    <thead><tr className="text-left text-xs text-zinc-500 border-b border-zinc-800">
                        <th className="py-2 pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Phone</th><th className="pr-4">Attempts</th><th></th></tr></thead>
                    <tbody>
                        {list.map(c => (
                            <tr key={c.id} className="border-b border-zinc-900" data-testid={`candidate-${c.id}`}>
                                <td className="py-2.5 pr-4">{c.name}</td><td className="pr-4 text-zinc-400">{c.email}</td>
                                <td className="pr-4 text-zinc-400">{c.phone}</td><td className="pr-4">{c.attempt_count}</td>
                                <td className="text-right">{loginMethod === 'password' && <button onClick={() => reissue(c.id)} className="text-xs text-indigo-400 hover:text-indigo-300 flex items-center gap-1 ml-auto"><Key size={13} /> Reissue</button>}</td>
                            </tr>
                        ))}
                    </tbody>
                </table></div>
            )}
            {add && <AddCandidateModal campaignId={campaignId} onClose={() => setAdd(false)} onCreated={(c) => { setCreated(c); setAdd(false); load(); }} />}
            {bulk && <BulkCandidateModal campaignId={campaignId} onClose={() => { setBulk(false); load(); }} />}
            {created && (
                <Modal title="Candidate Credential" onClose={() => setCreated(null)}>
                    {created.temp_password ? (
                        <div className="text-sm">
                            <p className="text-zinc-400 mb-2">Temporary password (share securely — shown once):</p>
                            <code className="block bg-zinc-900 border border-zinc-800 rounded px-4 py-3 text-indigo-300 text-lg" data-testid="temp-password">{created.temp_password}</code>
                        </div>
                    ) : <p className="text-sm text-zinc-400">Candidate created. They log in with {loginMethod}.</p>}
                    <button onClick={() => setCreated(null)} className="w-full mt-5 py-2.5 bg-zinc-800 hover:bg-zinc-700 rounded">Done</button>
                </Modal>
            )}
        </div>
    );
}

function AddCandidateModal({ campaignId, onClose, onCreated }) {
    const [f, setF] = useState({ name: '', email: '', phone: '', job_role: '' });
    const save = async () => {
        try { const r = await ax.post(`/campaigns/${campaignId}/candidates`, f); onCreated(r.data); toast.success('Candidate added'); }
        catch (e) { err(e); }
    };
    return (
        <Modal title="Add Candidate" onClose={onClose}>
            <div className="space-y-4" data-testid="candidate-form">
                <Field label="Name *"><input className="inp" data-testid="cand-name" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
                <Field label="Email *"><input className="inp" data-testid="cand-email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></Field>
                <Field label="Phone"><input className="inp" data-testid="cand-phone" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></Field>
                <Field label="Job Role"><input className="inp" value={f.job_role} onChange={e => setF({ ...f, job_role: e.target.value })} /></Field>
                <button onClick={save} data-testid="save-candidate" className="w-full py-2.5 btn-p rounded font-medium">Add Candidate</button>
            </div>
        </Modal>
    );
}

function BulkCandidateModal({ campaignId, onClose }) {
    const [text, setText] = useState('');
    const run = async () => {
        const rows = text.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
            const [name, email, phone] = l.split(',').map(x => (x || '').trim());
            return { name, email, phone };
        });
        try { const r = await ax.post(`/campaigns/${campaignId}/candidates/bulk`, { candidates: rows });
            toast.success(`Added ${r.data.created_count}, skipped ${r.data.skipped}`); onClose(); } catch (e) { err(e); }
    };
    return (
        <Modal title="Bulk Upload Candidates" onClose={onClose} wide>
            <p className="text-xs text-zinc-500 mb-2">One per line: <code>Name, email@x.com, 9999999999</code></p>
            <textarea className="inp font-mono text-xs" rows={8} value={text} onChange={e => setText(e.target.value)} data-testid="bulk-cand-text" />
            <button onClick={run} className="w-full mt-4 py-2.5 btn-p rounded font-medium" data-testid="bulk-cand-submit">Upload</button>
        </Modal>
    );
}

// ─────────────────────────── Form Builder ───────────────────────────
function FormTab({ camp, reload }) {
    const [fields, setFields] = useState(camp.form_fields || []);
    const [instr, setInstr] = useState(camp.general_instructions || '');
    const add = () => setFields([...fields, { key: `field_${fields.length + 1}`, label: '', type: 'text', required: false, order: fields.length + 1, options: [] }]);
    const set = (i, k, v) => { const f = [...fields]; f[i] = { ...f[i], [k]: v }; setFields(f); };
    const rm = (i) => setFields(fields.filter((_, idx) => idx !== i));
    const save = async () => {
        try {
            await ax.put(`/campaigns/${camp.id}`, {
                name: camp.name, description: camp.description, job_role: camp.job_role, login_method: camp.login_method,
                general_instructions: instr, form_fields: fields.map((f, i) => ({ ...f, order: i + 1 })),
            });
            toast.success('Form saved'); reload();
        } catch (e) { err(e); }
    };
    return (
        <div className="max-w-2xl">
            <Field label="General Instructions (shown before Round 1)"><textarea className="inp mb-6" rows={3} value={instr} onChange={e => setInstr(e.target.value)} data-testid="general-instructions" /></Field>
            <div className="flex justify-between items-center mb-4">
                <span className="text-sm font-semibold text-zinc-300">Registration Form Fields</span>
                <button onClick={add} data-testid="add-field-btn" className="text-xs text-indigo-400 hover:text-indigo-300 flex items-center gap-1"><Plus size={13} /> Add Field</button>
            </div>
            <div className="space-y-3" data-testid="form-fields">
                {fields.map((f, i) => (
                    <div key={i} className="bg-zinc-900 border border-zinc-800 rounded-lg p-4 space-y-3" data-testid={`field-${i}`}>
                        <div className="grid grid-cols-2 gap-3">
                            <input className="inp" placeholder="Field key" value={f.key} onChange={e => set(i, 'key', e.target.value)} />
                            <input className="inp" placeholder="Label" value={f.label} onChange={e => set(i, 'label', e.target.value)} data-testid={`field-label-${i}`} />
                        </div>
                        <div className="flex items-center gap-3">
                            <select className="inp flex-1" value={f.type} onChange={e => set(i, 'type', e.target.value)}>
                                {['text', 'email', 'phone', 'number', 'date', 'textarea', 'select', 'radio', 'checkbox'].map(t => <option key={t} value={t}>{t}</option>)}
                            </select>
                            <label className="flex items-center gap-2 text-sm text-zinc-400 whitespace-nowrap">
                                <input type="checkbox" checked={f.required} onChange={e => set(i, 'required', e.target.checked)} className="accent-indigo-500" /> Required
                            </label>
                            <button onClick={() => rm(i)} className="p-2 text-zinc-500 hover:text-rose-400"><Trash size={14} /></button>
                        </div>
                        {['select', 'radio', 'checkbox'].includes(f.type) && (
                            <input className="inp" placeholder="Options (comma separated)" value={(f.options || []).join(',')} onChange={e => set(i, 'options', e.target.value.split(',').map(x => x.trim()))} />
                        )}
                    </div>
                ))}
                {fields.length === 0 && <p className="text-xs text-zinc-600">No fields. The candidate will only see instructions.</p>}
            </div>
            <button onClick={save} data-testid="save-form" className="mt-6 px-6 py-2.5 btn-p rounded font-medium">Save Form</button>
        </div>
    );
}

// ─────────────────────────── Results ───────────────────────────
function ResultsTab({ campaignId, rounds }) {
    const [rows, setRows] = useState([]);
    const [fRound, setFRound] = useState('');
    const [fStatus, setFStatus] = useState('');
    const [detail, setDetail] = useState(null);
    const load = useCallback(async () => {
        try { const r = await ax.get(`/campaigns/${campaignId}/results`, { params: { round_id: fRound, status: fStatus } }); setRows(r.data.results || []); }
        catch (e) { err(e); }
    }, [campaignId, fRound, fStatus]);
    useEffect(() => { load(); }, [load]);
    const openDetail = async (id) => { try { const r = await ax.get(`/attempts/${id}`); setDetail(r.data); } catch (e) { err(e); } };
    const dl = (which) => window.open(`${API}/api/assess/admin/campaigns/${campaignId}/export/${which}.csv`, '_blank');

    return (
        <div>
            <div className="flex gap-3 mb-5 flex-wrap items-center">
                <select className="inp max-w-xs" value={fRound} onChange={e => setFRound(e.target.value)} data-testid="results-round-filter">
                    <option value="">All Rounds</option>
                    {rounds.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
                </select>
                <select className="inp max-w-xs" value={fStatus} onChange={e => setFStatus(e.target.value)} data-testid="results-status-filter">
                    <option value="">All Statuses</option>
                    <option value="submitted">Submitted</option>
                    <option value="auto_submitted_time">Auto (Time)</option>
                    <option value="auto_submitted_inactive">Auto (Inactivity)</option>
                    <option value="in_progress">In Progress</option>
                </select>
                <div className="ml-auto flex gap-2">
                    <button onClick={() => dl('results')} className="flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm" data-testid="export-results"><DownloadSimple size={15} /> Results CSV</button>
                    <button onClick={() => dl('answers')} className="flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm" data-testid="export-answers"><DownloadSimple size={15} /> Answers CSV</button>
                </div>
            </div>
            {rows.length === 0 ? <Empty label="No attempts yet." /> : (
                <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="results-table">
                    <thead><tr className="text-left text-xs text-zinc-500 border-b border-zinc-800">
                        <th className="py-2 pr-3">Candidate</th><th className="pr-3">Round</th><th className="pr-3">#</th><th className="pr-3">Status</th>
                        <th className="pr-3">Score</th><th className="pr-3">Shortlist</th><th></th></tr></thead>
                    <tbody>
                        {rows.map(r => (
                            <tr key={r.id} className="border-b border-zinc-900" data-testid={`result-${r.id}`}>
                                <td className="py-2.5 pr-3"><div>{r.candidate_name}</div><div className="text-xs text-zinc-500">{r.candidate_email}</div></td>
                                <td className="pr-3">{r.round_name}</td><td className="pr-3">{r.attempt_number}</td>
                                <td className="pr-3"><span className="text-xs">{r.status}</span></td>
                                <td className="pr-3">{r.score}/{r.max_score}</td>
                                <td className="pr-3">{r.shortlisted === null ? '—' : r.shortlisted ? <span className="text-emerald-400">Yes</span> : <span className="text-rose-400">No</span>}</td>
                                <td className="text-right"><button onClick={() => openDetail(r.id)} className="text-xs text-indigo-400 hover:text-indigo-300" data-testid={`view-attempt-${r.id}`}>Review</button></td>
                            </tr>
                        ))}
                    </tbody>
                </table></div>
            )}
            {detail && <AttemptDetailModal a={detail} onClose={() => setDetail(null)} />}
        </div>
    );
}

function AttemptDetailModal({ a, onClose }) {
    return (
        <Modal title={`${a.candidate_name} · ${a.round_name} · Attempt ${a.attempt_number}`} onClose={onClose} wide>
            <div className="text-sm text-zinc-400 mb-4 grid grid-cols-2 gap-2">
                <span>Status: <b className="text-white">{a.status}</b></span>
                <span>Score: <b className="text-white">{a.score}/{a.max_score} ({a.percentage}%)</b></span>
                <span>Start: {a.started_at}</span><span>End: {a.submitted_at}</span>
                <span>Reason: {a.submission_reason}</span><span>Shortlisted: {a.shortlisted === null ? '—' : a.shortlisted ? 'Yes' : 'No'}</span>
            </div>
            {a.incidents?.length > 0 && (
                <div className="mb-4 bg-amber-900/20 border border-amber-800 rounded p-3 text-xs text-amber-200">
                    <b>Activity incidents:</b> {a.incidents.map((i, k) => <span key={k}>{i.event_type} ({i.duration_seconds}s → {i.outcome}){k < a.incidents.length - 1 ? ', ' : ''}</span>)}
                </div>
            )}
            <div className="space-y-3" data-testid="attempt-questions">
                {a.questions.map(q => (
                    <div key={q.q_id} className="bg-zinc-900 border border-zinc-800 rounded p-3 text-sm">
                        <div className="flex gap-2"><span className="text-zinc-500">{q.number}.</span><span>{q.text}</span>
                            <span className={`ml-auto text-xs font-semibold ${q.awarded ? 'text-emerald-400' : 'text-rose-400'}`}>{q.awarded}/1</span></div>
                        <div className="text-xs text-zinc-500 mt-1 ml-5">
                            {q.type === 'mcq'
                                ? <>Candidate: {q.candidate_selected_option_id || '—'} · Correct: {q.correct_option_id}</>
                                : <>Candidate: "{q.candidate_text ?? '—'}" · Correct: "{q.correct_answer}"</>}
                        </div>
                    </div>
                ))}
            </div>
        </Modal>
    );
}

// ─────────────────────────── Incidents ───────────────────────────
function IncidentsTab({ campaignId }) {
    const [rows, setRows] = useState([]);
    useEffect(() => { ax.get(`/campaigns/${campaignId}/incidents`).then(r => setRows(r.data.incidents || [])).catch(e => err(e)); }, [campaignId]);
    return rows.length === 0 ? <Empty label="No activity incidents recorded." /> : (
        <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="incidents-table">
            <thead><tr className="text-left text-xs text-zinc-500 border-b border-zinc-800">
                <th className="py-2 pr-3">Candidate</th><th className="pr-3">Event</th><th className="pr-3">Duration</th><th className="pr-3">Threshold</th><th className="pr-3">Outcome</th><th className="pr-3">Source</th><th>Detected (IST)</th></tr></thead>
            <tbody>
                {rows.map((i, k) => (
                    <tr key={k} className="border-b border-zinc-900">
                        <td className="py-2.5 pr-3"><div>{i.candidate_name}</div><div className="text-xs text-zinc-500">{i.candidate_email}</div></td>
                        <td className="pr-3">{i.event_type}</td><td className="pr-3">{i.duration_seconds}s</td><td className="pr-3">{i.threshold}s</td>
                        <td className="pr-3"><span className={i.outcome === 'auto_submitted' ? 'text-rose-400' : 'text-zinc-400'}>{i.outcome}</span></td>
                        <td className="pr-3 text-zinc-500">{i.source}</td><td className="text-zinc-500">{i.detected_at}</td>
                    </tr>
                ))}
            </tbody>
        </table></div>
    );
}

// ─────────────────────────── Retakes ───────────────────────────
function RetakesTab({ campaignId, rounds }) {
    const [cands, setCands] = useState([]);
    const [retakes, setRetakes] = useState([]);
    const [f, setF] = useState({ candidate_id: '', round_id: '', reason: '' });
    const load = useCallback(async () => {
        const [c, r] = await Promise.all([ax.get(`/campaigns/${campaignId}/candidates`), ax.get(`/campaigns/${campaignId}/retakes`)]);
        setCands(c.data.candidates || []); setRetakes(r.data.retakes || []);
    }, [campaignId]);
    useEffect(() => { load(); }, [load]);
    const authorize = async () => {
        if (!f.candidate_id || !f.round_id || !f.reason.trim()) { toast.error('All fields required'); return; }
        try { await ax.post('/retakes', { campaign_id: campaignId, ...f }); toast.success('Retake authorized'); setF({ candidate_id: '', round_id: '', reason: '' }); load(); }
        catch (e) { err(e); }
    };
    return (
        <div>
            <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-5 mb-6 max-w-2xl" data-testid="retake-form">
                <h3 className="text-sm font-semibold mb-4">Authorize Another Attempt</h3>
                <div className="grid grid-cols-2 gap-3 mb-3">
                    <select className="inp" value={f.candidate_id} onChange={e => setF({ ...f, candidate_id: e.target.value })} data-testid="retake-candidate">
                        <option value="">Select candidate…</option>
                        {cands.map(c => <option key={c.id} value={c.id}>{c.name} ({c.email})</option>)}
                    </select>
                    <select className="inp" value={f.round_id} onChange={e => setF({ ...f, round_id: e.target.value })} data-testid="retake-round">
                        <option value="">Select round…</option>
                        {rounds.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
                    </select>
                </div>
                <input className="inp mb-3" placeholder="Reason (required, audited)" value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} data-testid="retake-reason" />
                <button onClick={authorize} className="px-5 py-2.5 btn-p rounded font-medium" data-testid="authorize-retake">Authorize Attempt</button>
            </div>
            <h3 className="text-sm font-semibold mb-3 text-zinc-300">Authorization History</h3>
            {retakes.length === 0 ? <Empty label="No retake authorizations." /> : (
                <div className="space-y-2" data-testid="retakes-list">
                    {retakes.map(r => (
                        <div key={r.id} className="bg-zinc-900 border border-zinc-800 rounded px-4 py-3 text-sm flex items-center gap-3">
                            <span>Attempt #{r.new_attempt_number}</span>
                            <span className="text-zinc-500">· {r.reason}</span>
                            <span className="text-xs text-zinc-600">by {r.admin} · {r.approved_at}</span>
                            <span className={`ml-auto text-xs ${r.consumed ? 'text-zinc-500' : 'text-emerald-400'}`}>{r.consumed ? 'Used' : 'Pending'}</span>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}

function Empty({ label }) {
    return <div className="text-center py-16 text-zinc-600" data-testid="empty-state">{label}</div>;
}
