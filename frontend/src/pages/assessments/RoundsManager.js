import { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Plus, X, Trash, PencilSimple, Copy, CheckCircle, Power, Eye } from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;
const ax = axios.create({ baseURL: `${API}/api/assess/admin`, withCredentials: true });
const err = (e, f) => toast.error(e.response?.data?.detail || f || 'Failed');
const inpCls = 'w-full bg-[#18181b] border border-[#27272a] rounded-md px-3 py-2 text-sm text-white outline-none focus:border-indigo-500';
const imgSrc = (u) => (!u ? '' : (u.startsWith('http') || u.startsWith('data:') ? u : `${API}${u}`));

const emptyRound = () => ({
    name: '', description: '', instructions: 'Answer all questions. The timer cannot be paused.',
    duration_minutes: 30, max_questions: 10, category_quotas: [],
    shuffle_questions: true, shuffle_options: true, shortlist_threshold: 0,
    shortlist_message: 'Congratulations! You have qualified for the next round.',
    not_shortlisted_message: 'Thank you for completing the assessment. You have not qualified for the next round.',
    thank_you_message: 'Thank you for completing the assessment.',
    continue_label: 'Continue to Next Round', final_label: 'Finish',
    activity_enforcement: true, inactivity_threshold_seconds: 5, form_fields: [], slug: '',
});

export default function RoundsManager() {
    const [rounds, setRounds] = useState([]);
    const [editing, setEditing] = useState(null);
    const load = useCallback(async () => {
        try { const r = await ax.get('/rounds'); setRounds(r.data.rounds || []); } catch (e) { err(e); }
    }, []);
    useEffect(() => { load(); }, [load]);

    const act = async (fn, msg) => { try { await fn(); toast.success(msg); load(); } catch (e) { err(e); } };

    return (
        <div data-testid="rounds-manager">
            <div className="flex justify-between items-center mb-5">
                <p className="text-sm text-zinc-400">{rounds.length} reusable round template(s). Build a round once, then select it in any campaign.</p>
                <button onClick={() => setEditing(emptyRound())} data-testid="add-round-btn" className="flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> Create Round</button>
            </div>
            {rounds.length === 0 ? <div className="text-center py-16 text-zinc-600">No round templates yet.</div> : (
                <div className="space-y-3" data-testid="rounds-list">
                    {rounds.map(r => (
                        <div key={r.id} className="bg-zinc-900 border border-zinc-800 rounded-lg px-5 py-4" data-testid={`round-${r.id}`}>
                            <div className="flex items-center gap-3 flex-wrap">
                                <span className="font-medium">{r.name}</span>
                                <span className={`px-2 py-0.5 text-[10px] uppercase font-semibold rounded border ${r.status === 'published' ? 'bg-emerald-900/40 text-emerald-300 border-emerald-700' : 'bg-zinc-800 text-zinc-400 border-zinc-700'}`}>{r.status}</span>
                                {!r.active && <span className="px-2 py-0.5 text-[10px] uppercase font-semibold rounded border bg-rose-900/30 text-rose-300 border-rose-800">inactive</span>}
                                <div className="ml-auto flex gap-2">
                                    {r.status !== 'published' && <button onClick={() => act(() => ax.post(`/rounds/${r.id}/publish`), 'Published')} data-testid={`publish-round-${r.id}`} className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 rounded text-xs font-medium flex items-center gap-1"><CheckCircle size={14} /> Publish</button>}
                                    <button onClick={() => act(() => r.active ? ax.post(`/rounds/${r.id}/deactivate`) : ax.post(`/rounds/${r.id}/activate`), r.active ? 'Deactivated' : 'Activated')} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded" title="Toggle active"><Power size={14} /></button>
                                    <button onClick={() => act(() => ax.post(`/rounds/${r.id}/duplicate`), 'Duplicated')} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded" title="Duplicate"><Copy size={14} /></button>
                                    <button onClick={() => setEditing(r)} data-testid={`edit-round-${r.id}`} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded"><PencilSimple size={14} /></button>
                                    <button onClick={() => act(() => ax.delete(`/rounds/${r.id}`), 'Archived')} className="p-2 text-zinc-500 hover:text-rose-400 hover:bg-zinc-800 rounded"><Trash size={14} /></button>
                                </div>
                            </div>
                            <div className="text-xs text-zinc-500 mt-2 flex gap-4 flex-wrap">
                                <span>{r.duration_minutes} min</span><span>{r.max_questions} questions/attempt</span>
                                <span>{r.question_count} in bank</span><span>Pass ≥ {r.shortlist_threshold}</span>
                                <span>Activity: {r.activity_enforcement ? `${r.inactivity_threshold_seconds}s` : 'off'}</span>
                                <span>Used in {r.usage_count} campaign(s)</span>
                            </div>
                        </div>
                    ))}
                </div>
            )}
            {editing && <RoundEditor round={editing} onClose={() => { setEditing(null); load(); }} />}
        </div>
    );
}

const SUBTABS = ['Settings', 'Question Bank', 'Form Builder', 'Instructions', 'Result Pages', 'Preview'];

function RoundEditor({ round, onClose }) {
    const [f, setF] = useState(round);
    const [sub, setSub] = useState('Settings');
    const [rid, setRid] = useState(round.id || null);
    const up = (k, v) => setF({ ...f, [k]: v });

    const save = async () => {
        try {
            if (rid) { await ax.put(`/rounds/${rid}`, f); toast.success('Round saved'); }
            else { const r = await ax.post('/rounds', f); setRid(r.data.id); setF({ ...f, id: r.data.id }); toast.success('Round created — now add questions'); }
        } catch (e) { err(e); }
    };

    return (
        <div className="fixed inset-0 z-50 bg-[#0a0a0a]" data-testid="round-editor">
            <header className="border-b border-zinc-800 px-6 py-4 flex items-center gap-4">
                <button onClick={onClose} className="p-2 hover:bg-zinc-800 rounded"><X size={20} /></button>
                <h2 className="font-semibold">{rid ? `Edit Round: ${f.name}` : 'Create Round'}</h2>
                <button onClick={save} data-testid="save-round" className="ml-auto px-5 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium">Save</button>
            </header>
            <div className="border-b border-zinc-800 px-6 flex gap-1 overflow-x-auto">
                {SUBTABS.map(t => {
                    const dis = !rid && t !== 'Settings';
                    return <button key={t} disabled={dis} onClick={() => setSub(t)} data-testid={`subtab-${t.replace(/ /g, '-').toLowerCase()}`}
                        className={`px-4 py-3 text-sm whitespace-nowrap border-b-2 ${sub === t ? 'border-indigo-500 text-white' : 'border-transparent text-zinc-500'} ${dis ? 'opacity-30 cursor-not-allowed' : 'hover:text-zinc-300'}`}>{t}</button>;
                })}
            </div>
            <main className="max-w-3xl mx-auto px-6 py-8 overflow-y-auto" style={{ maxHeight: 'calc(100vh - 120px)' }}>
                {!rid && sub !== 'Settings' && <p className="text-zinc-500">Save the round first.</p>}
                {sub === 'Settings' && <SettingsTab f={f} up={up} rid={rid} />}
                {sub === 'Question Bank' && rid && <RoundQuestions rid={rid} />}
                {sub === 'Form Builder' && rid && <RoundForm f={f} up={up} />}
                {sub === 'Instructions' && rid && <Field label="Candidate instructions (shown before the round starts)"><textarea className={inpCls} rows={6} value={f.instructions} onChange={e => up('instructions', e.target.value)} data-testid="round-instructions" /></Field>}
                {sub === 'Result Pages' && rid && <ResultPages f={f} up={up} />}
                {sub === 'Preview' && rid && <RoundPreview rid={rid} f={f} />}
            </main>
            <style>{`.tgl{width:40px;height:24px;border-radius:999px;position:relative;transition:background .2s}`}</style>
        </div>
    );
}

function Field({ label, children }) { return (<label className="block mb-4"><span className="text-xs text-zinc-400 mb-1.5 block">{label}</span>{children}</label>); }
function Toggle({ label, v, on, testid }) {
    return (<label className="flex items-center justify-between bg-zinc-900 border border-zinc-800 rounded px-3 py-2.5 cursor-pointer mb-4">
        <span className="text-sm text-zinc-300">{label}</span>
        <button type="button" onClick={() => on(!v)} data-testid={testid} className={`tgl ${v ? 'bg-indigo-600' : 'bg-zinc-700'}`}>
            <span className={`absolute top-0.5 w-5 h-5 bg-white rounded-full transition-all ${v ? 'left-[18px]' : 'left-0.5'}`} /></button></label>);
}

function SettingsTab({ f, up, rid }) {
    const [cats, setCats] = useState([]);
    useEffect(() => { if (rid) ax.get(`/rounds/${rid}/categories`).then(r => setCats(r.data.categories || [])).catch(() => {}); }, [rid]);
    const addQuota = () => up('category_quotas', [...(f.category_quotas || []), { category: cats[0]?.category || '', count: 1 }]);
    const setQuota = (i, k, v) => { const q = [...f.category_quotas]; q[i] = { ...q[i], [k]: k === 'count' ? parseInt(v || 0) : v }; up('category_quotas', q); };
    const rmQuota = (i) => up('category_quotas', f.category_quotas.filter((_, x) => x !== i));
    return (
        <div>
            <div className="grid grid-cols-2 gap-4">
                <Field label="Round Name *"><input className={inpCls} data-testid="round-name" value={f.name} onChange={e => up('name', e.target.value)} /></Field>
                <Field label="URL slug (auto)"><input className={inpCls} value={f.slug} onChange={e => up('slug', e.target.value)} placeholder="auto-generated" /></Field>
            </div>
            <Field label="Description"><input className={inpCls} value={f.description} onChange={e => up('description', e.target.value)} /></Field>
            <div className="grid grid-cols-3 gap-4">
                <Field label="Duration (min)"><input type="number" className={inpCls} data-testid="round-duration" value={f.duration_minutes} onChange={e => up('duration_minutes', parseInt(e.target.value || 1))} /></Field>
                <Field label="Max Questions/Attempt"><input type="number" className={inpCls} data-testid="round-maxq" value={f.max_questions} onChange={e => up('max_questions', parseInt(e.target.value || 1))} /></Field>
                <Field label="Shortlist Threshold"><input type="number" className={inpCls} data-testid="round-threshold" value={f.shortlist_threshold} onChange={e => up('shortlist_threshold', parseInt(e.target.value || 0))} /></Field>
            </div>
            <div className="border border-zinc-800 rounded-lg p-4 mb-4">
                <div className="flex items-center justify-between mb-2"><span className="text-xs text-zinc-400">Categories & Allocation (quotas must sum to Max Questions)</span>
                    <button onClick={addQuota} className="text-xs text-indigo-400 flex items-center gap-1"><Plus size={12} /> Add</button></div>
                {(f.category_quotas || []).map((q, i) => (
                    <div key={i} className="flex gap-2 mb-2">
                        <input className={inpCls + ' flex-1'} list="cat-list" value={q.category} onChange={e => setQuota(i, 'category', e.target.value)} placeholder="category" />
                        <input type="number" className={inpCls.replace('w-full', 'w-24 shrink-0')} value={q.count} onChange={e => setQuota(i, 'count', e.target.value)} />
                        <button onClick={() => rmQuota(i)} className="p-2 text-zinc-500 hover:text-rose-400"><Trash size={14} /></button>
                    </div>
                ))}
                <datalist id="cat-list">{cats.map(c => <option key={c.category} value={c.category}>{c.category} ({c.count})</option>)}</datalist>
                {(!f.category_quotas || f.category_quotas.length === 0) && <p className="text-xs text-zinc-600">No quotas — draw from the whole round bank.</p>}
            </div>
            <div className="grid grid-cols-2 gap-4">
                <Toggle label="Shuffle Questions" v={f.shuffle_questions} on={v => up('shuffle_questions', v)} />
                <Toggle label="Shuffle MCQ Options" v={f.shuffle_options} on={v => up('shuffle_options', v)} />
                <Toggle label="Screen-Activity Enforcement" v={f.activity_enforcement} on={v => up('activity_enforcement', v)} testid="round-activity" />
                <Field label="Inactivity Threshold (sec)"><input type="number" className={inpCls} value={f.inactivity_threshold_seconds} onChange={e => up('inactivity_threshold_seconds', parseInt(e.target.value || 5))} /></Field>
            </div>
        </div>
    );
}

const emptyQ = (rid) => ({ round_id: rid, text: '', type: 'mcq', category: 'General', image_url: '',
    options: [{ id: 'a', text: '' }, { id: 'b', text: '' }, { id: 'c', text: '' }, { id: 'd', text: '' }], correct_option_id: 'a', correct_answer: '' });

function RoundQuestions({ rid }) {
    const [list, setList] = useState([]);
    const [editing, setEditing] = useState(null);
    const [bulk, setBulk] = useState(false);
    const load = useCallback(async () => { try { const r = await ax.get('/questions', { params: { round_id: rid } }); setList(r.data.questions || []); } catch (e) { err(e); } }, [rid]);
    useEffect(() => { load(); }, [load]);
    const save = async (d) => { try { if (d.id) await ax.put(`/questions/${d.id}`, d); else await ax.post('/questions', d); toast.success('Saved'); setEditing(null); load(); } catch (e) { err(e); } };
    return (
        <div>
            <div className="flex justify-between mb-4"><p className="text-sm text-zinc-400">{list.length} questions</p>
                <div className="flex gap-2">
                    <button onClick={() => setBulk(true)} data-testid="open-bulk-import" className="px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-sm">Bulk Import</button>
                    <button onClick={() => setEditing(emptyQ(rid))} data-testid="add-question-btn" className="px-3 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium flex items-center gap-1"><Plus size={14} /> Add</button></div></div>
            <div className="space-y-2" data-testid="questions-list">
                {list.map(q => (
                    <div key={q.id} className="bg-zinc-900 border border-zinc-800 rounded px-4 py-3 flex items-start gap-3">
                        <span className="text-[10px] uppercase px-2 py-0.5 bg-zinc-800 rounded text-zinc-400 mt-0.5">{q.type}</span>
                        <div className="flex-1 min-w-0"><p className="text-sm truncate">{q.text}</p>
                            <p className="text-xs text-zinc-500">{q.category}{q.type === 'mcq' ? ` · correct: ${q.correct_option_id}` : ` · answer: ${q.correct_answer}`}</p></div>
                        <button onClick={() => setEditing(q)} className="p-2 bg-zinc-800 hover:bg-zinc-700 rounded"><PencilSimple size={13} /></button>
                        <button onClick={async () => { await ax.delete(`/questions/${q.id}`); load(); }} className="p-2 text-zinc-500 hover:text-rose-400"><Trash size={13} /></button>
                    </div>
                ))}
            </div>
            {editing && <QModal q={editing} onSave={save} onClose={() => setEditing(null)} />}
            {bulk && <BulkQ rid={rid} onClose={() => { setBulk(false); load(); }} />}
        </div>
    );
}

function QModal({ q, onSave, onClose }) {
    const [f, setF] = useState(q);
    const up = (k, v) => setF({ ...f, [k]: v });
    const setOpt = (i, v) => { const o = [...f.options]; o[i] = { ...o[i], text: v }; up('options', o); };
    const uploadImg = async (e) => {
        const file = e.target.files?.[0]; if (!file) return;
        const reader = new FileReader();
        reader.onload = async () => { try { const r = await ax.post('/questions/upload-image-file', { data_url: reader.result, round_id: f.round_id, question_logical_id: f.logical_id || null }); up('image_url', r.data.image_url); toast.success('Image uploaded'); } catch (er) { err(er); } };
        reader.readAsDataURL(file);
    };
    return (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4">
            <div className="bg-zinc-950 border border-zinc-800 rounded-lg w-full max-w-xl max-h-[90vh] overflow-y-auto p-6" data-testid="question-form">
                <div className="flex justify-between mb-4"><h3 className="font-semibold">{q.id ? 'Edit' : 'New'} Question</h3><button onClick={onClose}><X size={18} /></button></div>
                <div className="grid grid-cols-2 gap-4 mb-4">
                    <label><span className="text-xs text-zinc-400 mb-1.5 block">Type</span><select className={inpCls} data-testid="q-type" value={f.type} onChange={e => up('type', e.target.value)}>
                        <option value="mcq">MCQ</option><option value="short_text">Short Text</option><option value="long_text">Long Text</option><option value="exact_text">Exact Text</option><option value="numeric">Numeric</option></select></label>
                    <label><span className="text-xs text-zinc-400 mb-1.5 block">Category</span><input className={inpCls} data-testid="q-category" value={f.category} onChange={e => up('category', e.target.value)} /></label>
                </div>
                <Field label="Question Text *"><textarea className={inpCls} data-testid="q-text" rows={2} value={f.text} onChange={e => up('text', e.target.value)} /></Field>
                <div className="mb-4"><span className="text-xs text-zinc-400 mb-1.5 block">Image (optional)</span>
                    <input type="file" accept="image/*" onChange={uploadImg} className="text-xs text-zinc-400" data-testid="q-image" />
                    {f.image_url && <img src={imgSrc(f.image_url)} alt="" className="max-h-28 rounded border border-zinc-800 mt-2" />}</div>
                {f.type === 'mcq' ? (
                    <div className="space-y-2 mb-4">
                        <span className="text-xs text-zinc-400">Options — pick the correct one</span>
                        {f.options.map((o, i) => (<div key={o.id} className="flex items-center gap-2">
                            <input type="radio" name="c" checked={f.correct_option_id === o.id} onChange={() => up('correct_option_id', o.id)} data-testid={`q-correct-${o.id}`} className="accent-indigo-500" />
                            <span className="text-xs text-zinc-500 w-4">{o.id}</span>
                            <input className={inpCls} data-testid={`q-option-${o.id}`} value={o.text} onChange={e => setOpt(i, e.target.value)} /></div>))}
                    </div>
                ) : <Field label="Correct Answer (exact, case-sensitive) *"><input className={inpCls} data-testid="q-answer" value={f.correct_answer} onChange={e => up('correct_answer', e.target.value)} /></Field>}
                <button onClick={() => onSave(f)} data-testid="save-question" className="w-full py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium">Save Question</button>
            </div>
        </div>
    );
}

function RoundImages({ rid }) {
    const [imgs, setImgs] = useState([]);
    const load = useCallback(() => { ax.get(`/rounds/${rid}/images`).then(r => setImgs(r.data.images || [])).catch(() => {}); }, [rid]);
    useEffect(() => { load(); }, [load]);
    const upload = (e) => {
        const files = Array.from(e.target.files || []);
        files.forEach(file => {
            const reader = new FileReader();
            reader.onload = async () => {
                try { await ax.post('/questions/upload-image-file', { round_id: rid, filename: file.name, data_url: reader.result }); load(); }
                catch (er) { toast.error(`${file.name}: ${er.response?.data?.detail || 'failed'}`); }
            };
            reader.readAsDataURL(file);
        });
    };
    const del = async (id) => { try { await ax.delete(`/rounds/${rid}/images/${id}`); load(); } catch (er) { toast.error('Could not remove'); } };
    return (<div className="bg-zinc-900 border border-zinc-800 rounded-lg p-3" data-testid="round-image-library">
        <div className="flex items-center justify-between mb-2"><span className="text-xs font-medium text-zinc-300">Round Image Library ({imgs.length})</span>
            <label className="text-xs px-3 py-1.5 bg-indigo-700 hover:bg-indigo-600 rounded cursor-pointer" data-testid="bulk-image-upload">Upload Images<input type="file" accept="image/*" multiple className="hidden" onChange={upload} /></label></div>
        <p className="text-[11px] text-zinc-500 mb-2">Reference these by their exact filename in the <code>image_filename</code> column. Duplicate filenames are rejected.</p>
        <div className="flex flex-wrap gap-2">{imgs.map(im => (<div key={im.id} className="text-center relative group" data-testid={`lib-img-${im.filename}`} title={im.filename}>
            <img src={imgSrc(im.url)} alt={im.filename} title={im.filename} className="h-14 w-14 object-cover rounded border border-zinc-700" />
            <button onClick={() => del(im.id)} data-testid={`del-img-${im.id}`} className="absolute -top-1 -right-1 bg-rose-600 text-white rounded-full w-4 h-4 text-[10px] leading-none hidden group-hover:block">×</button>
            <div className="text-[10px] text-zinc-400 mt-0.5 max-w-[56px] truncate">{im.filename}</div></div>))}
            {imgs.length === 0 && <span className="text-xs text-zinc-600">No images uploaded yet.</span>}</div>
    </div>);
}

function BulkQ({ rid, onClose }) {
    const [mode, setMode] = useState('file');
    const [text, setText] = useState('');
    const [result, setResult] = useState(null);
    const runJson = async () => {
        let rows; try { rows = JSON.parse(text); } catch { toast.error('Invalid JSON'); return; }
        try { const r = await ax.post('/questions/bulk-import', { round_id: rid, questions: rows }); toast.success(`Imported ${r.data.created}${r.data.errors.length ? `, ${r.data.errors.length} errors` : ''}`); onClose(); } catch (e) { err(e); }
    };
    const runFile = async (e) => {
        const file = e.target.files?.[0]; if (!file) return;
        const reader = new FileReader();
        reader.onload = async () => {
            try {
                const r = await ax.post('/questions/bulk-upload-file', { round_id: rid, filename: file.name, content_b64: reader.result });
                setResult(r.data);
                toast.success(`Created ${r.data.created}, skipped ${r.data.duplicates_skipped} duplicate(s), ${r.data.errors.length} error(s)`);
            } catch (er) { err(er); }
        };
        reader.readAsDataURL(file);
    };
    return (<div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4">
        <div className="bg-zinc-950 border border-zinc-800 rounded-lg w-full max-w-xl p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between mb-3"><h3 className="font-semibold">Bulk Import Questions</h3><button onClick={onClose}><X size={18} /></button></div>
            <div className="flex gap-1 bg-zinc-900 border border-zinc-800 rounded-lg p-1 mb-4 w-fit">
                <button onClick={() => setMode('file')} data-testid="bulk-mode-file" className={`px-3 py-1.5 rounded text-xs ${mode === 'file' ? 'bg-indigo-700 text-white' : 'text-zinc-400'}`}>CSV / Excel file</button>
                <button onClick={() => setMode('json')} data-testid="bulk-mode-json" className={`px-3 py-1.5 rounded text-xs ${mode === 'json' ? 'bg-indigo-700 text-white' : 'text-zinc-400'}`}>JSON</button>
            </div>
            {mode === 'file' ? (<div>
                <div className="flex gap-2 mb-3 flex-wrap">
                    <button onClick={() => window.open(`${API}/api/assess/admin/questions/sample.csv`, '_blank')} className="text-xs px-3 py-2 bg-zinc-800 rounded" data-testid="dl-q-sample-csv">Download Sample CSV</button>
                    <button onClick={() => window.open(`${API}/api/assess/admin/questions/sample.xlsx`, '_blank')} className="text-xs px-3 py-2 bg-zinc-800 rounded" data-testid="dl-q-sample-xlsx">Download Sample Excel</button>
                </div>
                <RoundImages rid={rid} />
                <p className="text-xs text-zinc-500 mb-2 mt-3">Columns: <code>type, category, question, option1..option6, correct_option</code> (1-based for MCQ), <code>correct_answer</code> (non-MCQ), <code>image_filename</code> (must match an uploaded image above). Rows are validated; duplicates and missing images are reported and skipped (only the affected row).</p>
                <input type="file" accept=".csv,.xlsx" onChange={runFile} data-testid="bulk-q-file" className="text-xs text-zinc-400" />
                {result && <div className="mt-4 text-sm" data-testid="bulk-q-result">
                    <div className="text-emerald-400">Created: {result.created} · Duplicates skipped: {result.duplicates_skipped} · of {result.total_rows} rows</div>
                    {result.errors.length > 0 && <div className="mt-2 max-h-40 overflow-y-auto text-xs text-rose-300 space-y-1">{result.errors.map((e, i) => <div key={i}>Row {e.row}: {e.error}</div>)}</div>}
                    <button onClick={onClose} className="w-full mt-3 py-2 bg-zinc-800 rounded">Done</button>
                </div>}
            </div>) : (<div>
                <textarea className={inpCls + ' font-mono text-xs'} rows={10} value={text} onChange={e => setText(e.target.value)} data-testid="bulk-q-text"
                    placeholder={'[{"text":"2+2?","type":"mcq","category":"Apt","options":[{"id":"a","text":"3"},{"id":"b","text":"4"}],"correct_option_id":"b"}]'} />
                <button onClick={runJson} className="w-full mt-3 py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium" data-testid="bulk-q-submit">Import</button>
            </div>)}
        </div></div>);
}

function RoundForm({ f, up }) {
    const fields = f.form_fields || [];
    const add = () => up('form_fields', [...fields, { key: `field_${fields.length + 1}`, label: '', type: 'text', required: false, order: fields.length + 1, options: [] }]);
    const set = (i, k, v) => { const x = [...fields]; x[i] = { ...x[i], [k]: v }; up('form_fields', x); };
    const rm = (i) => up('form_fields', fields.filter((_, x) => x !== i));
    return (
        <div>
            <div className="flex justify-between mb-4"><span className="text-sm text-zinc-300">Registration form (collected once, before this round if it's Round 1)</span>
                <button onClick={add} data-testid="add-field-btn" className="text-xs text-indigo-400 flex items-center gap-1"><Plus size={12} /> Add Field</button></div>
            <div className="space-y-3" data-testid="form-fields">
                {fields.map((x, i) => (<div key={i} className="bg-zinc-900 border border-zinc-800 rounded p-4 space-y-2">
                    <div className="grid grid-cols-2 gap-2"><input className={inpCls} placeholder="key" value={x.key} onChange={e => set(i, 'key', e.target.value)} />
                        <input className={inpCls} placeholder="Label" value={x.label} onChange={e => set(i, 'label', e.target.value)} data-testid={`field-label-${i}`} /></div>
                    <div className="flex items-center gap-3"><select className={inpCls + ' flex-1'} value={x.type} onChange={e => set(i, 'type', e.target.value)}>
                        {['text', 'email', 'phone', 'number', 'date', 'textarea', 'select', 'radio', 'checkbox'].map(t => <option key={t}>{t}</option>)}</select>
                        <label className="flex items-center gap-2 text-sm text-zinc-400"><input type="checkbox" checked={x.required} onChange={e => set(i, 'required', e.target.checked)} className="accent-indigo-500" /> Required</label>
                        <button onClick={() => rm(i)} className="p-2 text-zinc-500 hover:text-rose-400"><Trash size={14} /></button></div>
                    {['select', 'radio', 'checkbox'].includes(x.type) && <input className={inpCls} placeholder="Options (comma separated)" value={(x.options || []).join(',')} onChange={e => set(i, 'options', e.target.value.split(',').map(y => y.trim()))} />}
                </div>))}
                {fields.length === 0 && <p className="text-xs text-zinc-600">No form fields — candidates go straight to the round.</p>}
            </div>
        </div>
    );
}

function ResultPages({ f, up }) {
    return (<div>
        <Field label="Shortlisted message"><textarea className={inpCls} rows={2} value={f.shortlist_message} onChange={e => up('shortlist_message', e.target.value)} data-testid="msg-shortlist" /></Field>
        <Field label="Not-shortlisted message"><textarea className={inpCls} rows={2} value={f.not_shortlisted_message} onChange={e => up('not_shortlisted_message', e.target.value)} data-testid="msg-notshortlist" /></Field>
        <Field label="Final thank-you message"><textarea className={inpCls} rows={2} value={f.thank_you_message} onChange={e => up('thank_you_message', e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-4">
            <Field label="Continue button label"><input className={inpCls} value={f.continue_label} onChange={e => up('continue_label', e.target.value)} /></Field>
            <Field label="Final button label"><input className={inpCls} value={f.final_label} onChange={e => up('final_label', e.target.value)} /></Field>
        </div>
    </div>);
}

function RoundPreview({ rid, f }) {
    const [data, setData] = useState(null);
    const [link, setLink] = useState('');
    const load = useCallback(() => { ax.get(`/rounds/${rid}/preview`).then(r => setData(r.data)).catch(() => {}); }, [rid]);
    useEffect(() => { load(); }, [load]);
    const makeLink = async () => { try { const r = await ax.post(`/rounds/${rid}/preview-link`); setLink(r.data.url); try { await navigator.clipboard?.writeText(r.data.url); toast.success('Secure preview link copied'); } catch { toast.success('Secure preview link generated — copy it below'); } } catch (e) { err(e); } };
    const qs = data?.questions || [];
    return (
        <div data-testid="round-preview">
            <div className="flex items-center gap-2 mb-4">
                <div className="bg-amber-900/20 border border-amber-800 rounded p-3 text-xs text-amber-200 flex gap-2 flex-1"><Eye size={16} /> Admin preview — a fresh random sample; no attempt or result is created.</div>
                <button onClick={load} className="text-xs px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded">Reshuffle</button>
                <button onClick={makeLink} data-testid="copy-preview-link" className="text-xs px-3 py-2 bg-indigo-700 hover:bg-indigo-600 rounded">Secure Link</button>
            </div>
            {link && <div className="text-xs text-indigo-300 break-all bg-zinc-900 border border-zinc-800 rounded p-2 mb-4" data-testid="preview-link">{link}</div>}
            {(data?.warnings || []).length > 0 && <div className="bg-rose-900/20 border border-rose-800 rounded p-3 text-xs text-rose-200 mb-4">Shortage: {data.warnings.join('; ')}</div>}
            <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-5">
                <p className="text-xs text-zinc-500">Candidates get {f.max_questions} question(s) · {f.duration_minutes} min · pass ≥ {f.shortlist_threshold}.</p>
                {f.activity_enforcement && <p className="text-xs text-amber-400 mt-2">Screen-activity rule: leaving the tab &gt; {f.inactivity_threshold_seconds}s auto-submits.</p>}
                <div className="mt-4 space-y-3">
                    {qs.map((q, i) => (<div key={q.q_id} className="border-t border-zinc-800 pt-3">
                        <p className="text-sm">{q.number}. {q.text} <span className="text-xs text-zinc-500">[{q.category}]</span></p>
                        {q.image_url && <img src={imgSrc(q.image_url)} alt="" className="max-h-24 rounded mt-2" />}
                        {q.type === 'mcq' ? <div className="text-xs text-zinc-400 mt-1">{q.options.map(o => `${o.id}) ${o.text}`).join('   ')}</div> : <div className="text-xs text-zinc-600 mt-1">[typed answer]</div>}
                    </div>))}
                    {qs.length === 0 && <p className="text-xs text-zinc-600 mt-2">No questions available for this configuration yet.</p>}
                </div>
            </div>
        </div>
    );
}
