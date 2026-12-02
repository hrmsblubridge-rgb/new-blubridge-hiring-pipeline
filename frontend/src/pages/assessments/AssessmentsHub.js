import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { ArrowLeft, Plus, Exam, Users, ChartLineUp, Warning, X, CaretRight } from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;
const ax = axios.create({ baseURL: `${API}/api/assess/admin`, withCredentials: true });

const STATUS_STYLE = {
    draft: 'bg-zinc-800 text-zinc-300 border-zinc-700',
    published: 'bg-emerald-900/40 text-emerald-300 border-emerald-700',
    paused: 'bg-amber-900/40 text-amber-300 border-amber-700',
    closed: 'bg-rose-900/40 text-rose-300 border-rose-700',
};

const LOGIN_LABEL = { password: 'Email + Password', phone: 'Email + Phone', otp: 'Email + OTP' };

export default function AssessmentsHub() {
    const navigate = useNavigate();
    const [stats, setStats] = useState(null);
    const [campaigns, setCampaigns] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showCreate, setShowCreate] = useState(false);
    const [form, setForm] = useState({ name: '', description: '', job_role: '', login_method: 'password' });
    const [saving, setSaving] = useState(false);

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const [d, c] = await Promise.all([ax.get('/dashboard'), ax.get('/campaigns')]);
            setStats(d.data); setCampaigns(c.data.campaigns || []);
        } catch (e) { toast.error('Failed to load assessments'); }
        finally { setLoading(false); }
    }, []);
    useEffect(() => { load(); }, [load]);

    const create = async () => {
        if (!form.name.trim()) { toast.error('Campaign name is required'); return; }
        setSaving(true);
        try {
            const r = await ax.post('/campaigns', form);
            toast.success('Campaign created');
            setShowCreate(false); setForm({ name: '', description: '', job_role: '', login_method: 'password' });
            navigate(`/assessments/${r.data.id}`);
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        finally { setSaving(false); }
    };

    const STAT = [
        { k: 'campaigns', label: 'Campaigns', icon: Exam },
        { k: 'candidates', label: 'Candidates', icon: Users },
        { k: 'completed_attempts', label: 'Completed Attempts', icon: ChartLineUp },
        { k: 'incidents', label: 'Activity Incidents', icon: Warning },
    ];

    return (
        <div className="min-h-screen bg-[#0a0a0a] text-white" data-testid="assessments-hub">
            <header className="border-b border-zinc-800 px-8 py-5 flex items-center gap-4">
                <button onClick={() => navigate('/home')} data-testid="back-btn" className="p-2 hover:bg-zinc-800 rounded"><ArrowLeft size={20} /></button>
                <div>
                    <h1 className="text-xl font-semibold tracking-tight">Online Assessments</h1>
                    <p className="text-xs text-zinc-500">Development module · isolated from the hiring pipeline</p>
                </div>
                <button onClick={() => setShowCreate(true)} data-testid="new-campaign-btn" className="ml-auto flex items-center gap-2 px-4 py-2 bg-indigo-700 hover:bg-indigo-600 rounded text-sm font-medium"><Plus size={16} /> New Campaign</button>
            </header>

            <main className="max-w-6xl mx-auto px-6 py-8">
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-10" data-testid="stats-row">
                    {STAT.map(s => (
                        <div key={s.k} className="bg-zinc-900 border border-zinc-800 rounded-lg p-5">
                            <s.icon size={22} className="text-indigo-400 mb-3" weight="duotone" />
                            <div className="text-3xl font-bold" data-testid={`stat-${s.k}`}>{stats ? stats[s.k] : '—'}</div>
                            <div className="text-xs text-zinc-500 mt-1">{s.label}</div>
                        </div>
                    ))}
                </div>

                <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-400 mb-4">Campaigns</h2>
                {loading ? <div className="text-center py-20 text-zinc-500">Loading…</div> :
                 campaigns.length === 0 ? (
                    <div className="text-center py-20 text-zinc-600" data-testid="empty-campaigns">
                        <Exam size={48} className="mx-auto mb-4 text-zinc-700" weight="duotone" />
                        <p>No campaigns yet. Create your first assessment campaign.</p>
                    </div>
                 ) : (
                    <div className="space-y-3" data-testid="campaign-list">
                        {campaigns.map(c => (
                            <button key={c.id} onClick={() => navigate(`/assessments/${c.id}`)} data-testid={`campaign-${c.id}`}
                                className="w-full text-left bg-zinc-900 border border-zinc-800 hover:border-indigo-700 rounded-lg px-5 py-4 flex items-center gap-4 transition-colors">
                                <div className="min-w-0 flex-1">
                                    <div className="flex items-center gap-3">
                                        <span className="font-medium truncate">{c.name}</span>
                                        <span className={`px-2 py-0.5 text-[10px] uppercase tracking-wide font-semibold rounded border ${STATUS_STYLE[c.status] || STATUS_STYLE.draft}`}>{c.status}</span>
                                    </div>
                                    <div className="text-xs text-zinc-500 mt-1 flex gap-4 flex-wrap">
                                        <span>{c.job_role || 'No role'}</span>
                                        <span>{LOGIN_LABEL[c.login_method]}</span>
                                        <span>{c.round_count} rounds</span>
                                        <span>{c.candidate_count} candidates</span>
                                    </div>
                                </div>
                                <CaretRight size={18} className="text-zinc-600 shrink-0" />
                            </button>
                        ))}
                    </div>
                 )}
            </main>

            {showCreate && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" data-testid="create-modal">
                    <div className="bg-zinc-950 border border-zinc-800 rounded-lg w-full max-w-md p-6">
                        <div className="flex items-center justify-between mb-5">
                            <h3 className="text-lg font-semibold">New Campaign</h3>
                            <button onClick={() => setShowCreate(false)} className="p-1 hover:bg-zinc-800 rounded"><X size={18} /></button>
                        </div>
                        <div className="space-y-4">
                            <Field label="Campaign Name *">
                                <input data-testid="campaign-name-input" className="inp" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="e.g. BluBridge Technical Assessment" />
                            </Field>
                            <Field label="Job Role">
                                <input data-testid="campaign-role-input" className="inp" value={form.job_role} onChange={e => setForm({ ...form, job_role: e.target.value })} />
                            </Field>
                            <Field label="Description">
                                <textarea data-testid="campaign-desc-input" className="inp" rows={2} value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} />
                            </Field>
                            <Field label="Candidate Login Method">
                                <select data-testid="campaign-login-select" className="inp" value={form.login_method} onChange={e => setForm({ ...form, login_method: e.target.value })}>
                                    <option value="password">Email + Unique Password</option>
                                    <option value="phone">Email + Registered Phone</option>
                                    <option value="otp">Email + OTP (mocked)</option>
                                </select>
                            </Field>
                        </div>
                        <div className="flex gap-3 mt-6">
                            <button onClick={create} disabled={saving} data-testid="create-campaign-submit" className="flex-1 py-2.5 bg-indigo-700 hover:bg-indigo-600 rounded font-medium disabled:opacity-50">{saving ? 'Creating…' : 'Create Campaign'}</button>
                            <button onClick={() => setShowCreate(false)} className="px-5 py-2.5 bg-zinc-800 hover:bg-zinc-700 rounded">Cancel</button>
                        </div>
                    </div>
                </div>
            )}
            <style>{`.inp{width:100%;background:#18181b;border:1px solid #27272a;border-radius:6px;padding:8px 12px;font-size:14px;color:#fff;outline:none}.inp:focus{border-color:#6366f1}`}</style>
        </div>
    );
}

function Field({ label, children }) {
    return (<label className="block"><span className="text-xs text-zinc-400 mb-1.5 block">{label}</span>{children}</label>);
}
