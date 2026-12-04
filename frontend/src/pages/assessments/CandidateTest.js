import { useState, useEffect, useRef, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Clock, Warning, CheckCircle, XCircle, CaretLeft, CaretRight, FloppyDisk, LockKey, VideoCamera, Microphone, Monitor } from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;
const imgSrc = (u) => (!u ? '' : (u.startsWith('http') || u.startsWith('data:') ? u : `${API}${u}`));
const CONSENT_VERSION = 'rec-consent-v1';

// Shared recording controller: created once per login in the top-level component so it
// survives every phase change (form/instructions/test/result). It keeps the streams and
// recorders alive, re-creates a recorder if it stops unexpectedly mid-session, flushes the
// final chunk, and only finalizes on an authorized lifecycle event (attempt end).
function useRecordingController(cax) {
    const ref = useRef({ active: false, sid: null, tracks: [], recorders: [], seqs: {}, pending: [], finalizing: false });

    const mimeFor = () => (MediaRecorder.isTypeSupported('video/webm;codecs=vp9,opus') ? 'video/webm;codecs=vp9,opus'
        : MediaRecorder.isTypeSupported('video/webm;codecs=vp8,opus') ? 'video/webm;codecs=vp8,opus' : 'video/webm');

    const startRecorder = useCallback((stream, rtype) => {
        const s = ref.current;
        const mr = new MediaRecorder(stream, { mimeType: mimeFor() });
        mr.ondataavailable = (e) => {
            if (!e.data || !e.data.size) return;
            const seq = s.seqs[rtype]++;
            const fd = new FormData();
            fd.append('recording_type', rtype); fd.append('seq', seq);
            fd.append('file', e.data, `${rtype}_${seq}.webm`);
            s.pending.push(cax('post', `/candidate/recording/${s.sid}/chunk`, fd).catch(() => {}));
        };
        mr.onstop = () => {
            // auto-heal: if the session is still live and this was not an intentional stop,
            // immediately resume capture so navigating between screens never ends recording.
            if (s.finalizing || !s.active) return;
            if (stream.getTracks().some(t => t.readyState === 'live')) {
                try { const nm = startRecorder(stream, rtype); s.recorders = s.recorders.map(r => r.rtype === rtype ? nm : r); } catch {}
            }
        };
        mr.onerror = () => { try { if (mr.state !== 'inactive') mr.stop(); } catch {} };
        mr.start(5000);
        return { mr, rtype, stream };
    }, [cax]);

    const begin = useCallback((sid, pairs) => {
        const s = ref.current;
        s.active = true; s.sid = sid; s.finalizing = false; s.pending = [];
        s.seqs = {}; pairs.forEach(p => { s.seqs[p.rtype] = 0; });
        s.tracks = pairs.flatMap(p => p.stream.getTracks());
        s.recorders = pairs.map(p => startRecorder(p.stream, p.rtype));
    }, [startRecorder]);

    const stop = useCallback(async (abandon) => {
        const s = ref.current;
        if (s.finalizing || (!s.active && !s.sid)) return;   // idempotent across submit + result-continue
        s.finalizing = true; s.active = false;
        const sid = s.sid;
        s.recorders.forEach(r => { try { if (r.mr.state === 'recording') r.mr.requestData(); } catch {} });
        await new Promise(res => setTimeout(res, 350));       // let the flushed chunk reach the queue
        await Promise.allSettled(s.pending);                  // ensure final chunks are uploaded first
        s.recorders.forEach(r => { try { if (r.mr.state !== 'inactive') r.mr.stop(); } catch {} });
        s.tracks.forEach(t => { try { t.stop(); } catch {} });
        if (sid && !abandon) { try { await cax('post', `/candidate/recording/${sid}/finalize`); } catch {} }
        if (sid && abandon) { try { await cax('post', `/candidate/recording/${sid}/abandon`); } catch {} }
        ref.current = { active: false, sid: null, tracks: [], recorders: [], seqs: {}, pending: [], finalizing: false };
    }, [cax]);

    return { ref, begin, stop };
}

export default function CandidateTest() {
    const { campaignId } = useParams();
    const tokenKey = `assess_token_${campaignId}`;
    const [token, setToken] = useState(() => localStorage.getItem(tokenKey) || '');
    const [phase, setPhase] = useState('loading');  // loading|closed|login|flow|form|instructions|test|result
    const [campaign, setCampaign] = useState(null);
    const [me, setMe] = useState(null);
    const [st, setSt] = useState(null);           // sequential state (one step only)
    const [recCfg, setRecCfg] = useState({ enabled: false });
    const [recReady, setRecReady] = useState(false);
    const rec = useRecordingController((m, p, d) => cax(m, p, d));
    const [pendingRound, setPendingRound] = useState(null);
    const [attempt, setAttempt] = useState(null);
    const [result, setResult] = useState(null);

    const cax = useCallback((method, path, data) => axios({
        method, url: `${API}/api/assess${path}`, data,
        headers: token ? { Authorization: `Bearer ${token}` } : {},
    }), [token]);

    const loadState = useCallback(async () => {
        const r = await cax('get', '/candidate/state'); setSt(r.data); return r.data;
    }, [cax]);

    const didBoot = useRef(false);
    useEffect(() => {
        if (didBoot.current) return;
        didBoot.current = true;
        (async () => {
            try {
                const c = await axios.get(`${API}/api/assess/public/campaign/${campaignId}`);
                setCampaign(c.data);
                if (!c.data.open) { setPhase('closed'); return; }
                if (token) {
                    try { const m = await cax('get', '/candidate/me'); setMe(m.data); await loadState(); try { const rc = await cax('get', '/candidate/recording/config'); setRecCfg(rc.data); } catch {} setPhase('flow'); return; }
                    catch { localStorage.removeItem(tokenKey); setToken(''); }
                }
                setPhase('login');
            } catch { setPhase('closed'); }
        })();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [campaignId]);

    if (phase === 'loading') return <Center>Loading…</Center>;
    if (phase === 'closed') return <Center><div className="text-center"><LockKey size={48} className="mx-auto mb-4 text-slate-400" /><p className="text-lg font-medium text-slate-700">{campaign?.name || 'Assessment'}</p><p className="text-slate-500 mt-2">{campaign?.message || 'This assessment is not currently available.'}</p></div></Center>;

    if (phase === 'login') return <LoginScreen campaign={campaign} campaignId={campaignId} onLogin={async (tok) => {
        localStorage.setItem(tokenKey, tok); setToken(tok);
    }} />;

    return (
        <div className="min-h-screen bg-slate-50 text-slate-900">
            <Header campaign={campaign} me={me} onLogout={() => { localStorage.removeItem(tokenKey); setToken(''); setPhase('login'); }} />
            <main className="max-w-3xl mx-auto px-4 py-8">
                {phase === 'flow' && st && recCfg.enabled && !recReady && (st.stage === 'needs_form' || st.stage === 'round') && st.round &&
                    <RecordingGate roundId={st.round.id} rec={rec} cax={cax} onReady={() => setRecReady(true)} />}
                {phase === 'flow' && st && (!recCfg.enabled || recReady || !(st.stage === 'needs_form' || st.stage === 'round') || !st.round) && <FlowGate st={st}
                    onFillForm={() => setPhase('form')}
                    onBeginRound={(r) => { setPendingRound(r); setPhase('instructions'); }}
                    onResume={(r) => resumeRound(r)} />}
                {phase === 'form' && <FormScreen fields={st?.form_fields || []} cax={cax} onDone={async () => { const s = await loadState(); if (s?.round && s.stage === 'round') { setPendingRound(s.round); setPhase('instructions'); } else { setPhase('flow'); } }} />}
                {phase === 'instructions' && pendingRound && <Instructions round={pendingRound} onBegin={() => beginRound(pendingRound)} onBack={async () => { await loadState(); setPhase('flow'); }} />}
                {phase === 'test' && attempt && <TestScreen attempt={attempt} cax={cax} rec={rec} recEnabled={recCfg.enabled} onFinished={(res) => { setResult(res); setPhase('result'); }} />}
                {phase === 'result' && result && <ResultScreen result={result} rec={rec} recEnabled={recCfg.enabled} onContinue={async () => { setRecReady(false); await loadState(); setPhase('flow'); }} />}
            </main>
        </div>
    );

    async function resumeRound(r) {
        try { const a = await cax('post', `/candidate/rounds/${r.id}/start`); setAttempt(a.data); setPhase('test'); }
        catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
    }
    async function beginRound(r) {
        try { const a = await cax('post', `/candidate/rounds/${r.id}/start`); setAttempt(a.data); setPhase('test'); }
        catch (e) { toast.error(e.response?.data?.detail || 'Could not start'); await loadState(); setPhase('flow'); }
    }
}

function Center({ children }) {
    return <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">{children}</div>;
}
function Header({ campaign, me, onLogout }) {
    return (
        <header className="bg-white border-b border-slate-200 px-6 py-4 flex items-center gap-3">
            <img src="/blubridge-logo.webp" alt="BluBridge Technologies" className="h-7 w-auto shrink-0" data-testid="brand-logo" />
            <div className="border-l border-slate-200 pl-3"><div className="font-semibold text-slate-800" data-testid="camp-name">{campaign?.name}</div>
                <div className="text-xs text-slate-500">{campaign?.job_role}</div></div>
            {me && <div className="ml-auto flex items-center gap-4"><span className="text-sm text-slate-600" data-testid="cand-name">{me.candidate?.name}</span>
                <button onClick={onLogout} className="text-xs text-slate-400 hover:text-slate-600" data-testid="logout-btn">Log out</button></div>}
        </header>
    );
}

// ─────────────────────── Sequential flow gate (one step only) ───────────────────────
function DateBanner({ st }) {
    if (!st.test_date) return <div className="mb-6 rounded-xl px-4 py-3 text-sm border bg-amber-50 border-amber-200 text-amber-800" data-testid="no-date-banner">No test date has been assigned yet. Please contact the administrator.</div>;
    const ds = st.date_state;
    return (<div className={`mb-6 rounded-xl px-4 py-3 text-sm border flex items-center gap-2 ${ds === 'today' ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : ds === 'before' ? 'bg-indigo-50 border-indigo-200 text-indigo-800' : 'bg-rose-50 border-rose-200 text-rose-800'}`} data-testid="test-date-banner">
        <span className="font-medium">Assigned test date: {st.test_date} (IST).</span>
        <span>{ds === 'today' ? 'You may take your assessment today.' : ds === 'before' ? 'Please return on your assigned date to begin.' : 'Your assigned date has passed — contact the administrator.'}</span>
    </div>);
}

function FlowGate({ st, onFillForm, onBeginRound, onResume }) {
    if (st.stage === 'completed') {
        return (<div className="bg-white border border-slate-200 rounded-xl p-8 text-center" data-testid="completion-screen">
            <CheckCircle size={56} className="mx-auto text-emerald-500 mb-4" weight="fill" />
            <h2 className="text-xl font-bold text-slate-800">Assessment Complete</h2>
            <p className="text-sm text-slate-600 mt-3 max-w-md mx-auto" data-testid="completion-message">{st.neutral_message || 'Thank you for completing your assessment. Your responses have been submitted successfully.'}</p>
        </div>);
    }
    if (st.stage === 'no_date' || (st.stage === 'scheduled')) {
        return (<div data-testid="candidate-gate"><DateBanner st={st} />
            {st.round && <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid="scheduled-round">
                <h2 className="text-lg font-bold text-slate-800">Round {st.round.order}: {st.round.name}</h2>
                <p className="text-sm text-slate-500 mt-2">{st.date_state === 'after' ? 'Your assigned test date has passed. Please contact the administrator.' : 'This round will be available on your assigned test date (IST).'}</p>
            </div>}
        </div>);
    }
    if (st.stage === 'needs_form') {
        return (<div data-testid="candidate-gate"><DateBanner st={st} />
            <div className="bg-white border border-slate-200 rounded-xl p-6">
                <h2 className="text-lg font-bold text-slate-800 mb-1">Round {st.round?.order}: {st.round?.name}</h2>
                <p className="text-sm text-slate-500 mb-4">Please complete your registration details to begin.</p>
                <button onClick={onFillForm} data-testid="fill-form-btn" className="px-6 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium">Continue to Registration</button>
            </div></div>);
    }
    // stage 'round'
    const r = st.round;
    return (<div data-testid="candidate-gate"><DateBanner st={st} />
        {st.is_next && <div className="mb-4 rounded-xl px-4 py-3 text-sm border bg-emerald-50 border-emerald-200 text-emerald-800" data-testid="next-round-message">{st.neutral_message || 'Your next assessment round is available.'}</div>}
        <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid={`round-card-${r.id}`}>
            <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                    <div className="font-semibold text-slate-800">Round {r.order}: {r.name}</div>
                    <div className="text-xs text-slate-500 mt-1 flex gap-3 flex-wrap">
                        <span>{r.duration_minutes} min</span><span>{r.max_questions} question{r.max_questions === 1 ? '' : 's'}</span>
                        {r.activity_enforcement && <span className="text-amber-600">Screen-activity monitored ({r.inactivity_threshold_seconds}s)</span>}
                    </div>
                </div>
                {st.active_attempt_id
                    ? <button onClick={() => onResume(r)} data-testid={`resume-round-${r.id}`} className="bg-amber-500 hover:bg-amber-600 text-white rounded-lg px-5 py-2.5 text-sm font-medium whitespace-nowrap">Resume</button>
                    : <button onClick={() => onBeginRound(r)} data-testid={`start-round-${r.id}`} className="bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg px-5 py-2.5 text-sm font-medium whitespace-nowrap">{st.is_retake ? 'Start Retake' : 'Start Round'}</button>}
            </div>
        </div>
    </div>);
}

// ─────────────────────── Login ───────────────────────
function LoginScreen({ campaign, campaignId, onLogin }) {
    const [email, setEmail] = useState('');
    const [secret, setSecret] = useState('');
    const [otpSent, setOtpSent] = useState(false);
    const [busy, setBusy] = useState(false);
    const [method, setMethod] = useState(campaign?.login_method || 'password');

    // resolve the candidate-specific effective login method (YES/NO override)
    const resolveMethod = async () => {
        if (!email || !email.includes('@')) return;
        try {
            const r = await axios.post(`${API}/api/assess/public/login-method`, { campaign_id: campaignId, email });
            setMethod(r.data.method);
        } catch { /* keep campaign default */ }
    };

    const requestOtp = async () => {
        if (!email) { toast.error('Enter your email'); return; }
        setBusy(true);
        try {
            const r = await axios.post(`${API}/api/assess/public/request-otp`, { campaign_id: campaignId, email });
            setOtpSent(true);
            if (r.data.dev_otp) toast.success(`Dev OTP: ${r.data.dev_otp}`, { duration: 10000 });
            else toast.success('If registered, a code was sent.');
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        finally { setBusy(false); }
    };
    const submit = async () => {
        setBusy(true);
        try {
            const body = { campaign_id: campaignId, email };
            if (method === 'password') body.password = secret;
            else if (method === 'phone') body.phone = secret;
            else body.otp = secret;
            const r = await axios.post(`${API}/api/assess/public/login`, body);
            await onLogin(r.data.token);
            window.location.reload();
        } catch (e) { toast.error(e.response?.data?.detail || 'Login failed'); }
        finally { setBusy(false); }
    };

    return (
        <Center>
            <div className="bg-white border border-slate-200 rounded-2xl shadow-sm w-full max-w-sm p-8" data-testid="login-card">
                <img src="/blubridge-logo.webp" alt="BluBridge Technologies" className="h-8 w-auto mb-5" data-testid="login-logo" />
                <h1 className="text-xl font-bold text-slate-800">{campaign?.name}</h1>
                <p className="text-sm text-slate-500 mt-1 mb-6">Sign in to begin your assessment.</p>
                <label className="block mb-4"><span className="text-xs font-medium text-slate-500 mb-1 block">Email</span>
                    <input className="finp" data-testid="login-email" value={email} onChange={e => setEmail(e.target.value)} onBlur={resolveMethod} /></label>
                {method === 'otp' ? (
                    <>
                        {!otpSent ? <button onClick={requestOtp} disabled={busy} className="fbtn" data-testid="request-otp">{busy ? 'Sending…' : 'Send Code'}</button> : (
                            <>
                                <label className="block mb-4"><span className="text-xs font-medium text-slate-500 mb-1 block">One-Time Code</span>
                                    <input className="finp" data-testid="login-otp" value={secret} onChange={e => setSecret(e.target.value)} /></label>
                                <button onClick={submit} disabled={busy} className="fbtn" data-testid="login-submit">Verify & Sign In</button>
                            </>
                        )}
                    </>
                ) : (
                    <>
                        <label className="block mb-5"><span className="text-xs font-medium text-slate-500 mb-1 block">{method === 'phone' ? 'Registered Phone' : 'Password'}</span>
                            <input type={method === 'phone' ? 'text' : 'password'} className="finp" data-testid="login-secret" value={secret} onChange={e => setSecret(e.target.value)} /></label>
                        <button onClick={submit} disabled={busy} className="fbtn" data-testid="login-submit">{busy ? 'Signing in…' : 'Sign In'}</button>
                    </>
                )}
            </div>
            <style>{`.finp{width:100%;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;font-size:14px;outline:none}.finp:focus{border-color:#4f46e5;box-shadow:0 0 0 3px #e0e7ff}.fbtn{width:100%;background:#4f46e5;color:#fff;border-radius:8px;padding:11px;font-weight:600;font-size:14px}.fbtn:hover{background:#4338ca}.fbtn:disabled{opacity:.6}`}</style>
        </Center>
    );
}

// ─────────────────────── Form ───────────────────────
function FormScreen({ fields = [], cax, onDone }) {
    const [vals, setVals] = useState({});
    const [busy, setBusy] = useState(false);
    const submit = async () => {
        setBusy(true);
        try { await cax('post', '/candidate/form', { responses: vals }); toast.success('Details saved'); onDone(); }
        catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        finally { setBusy(false); }
    };
    return (
        <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid="form-screen">
            <h2 className="text-lg font-bold text-slate-800 mb-1">Registration</h2>
            <p className="text-sm text-slate-500 mb-5">Please fill in your details. This is collected once.</p>
            <div className="space-y-4">
                {fields.map(f => (
                    <label key={f.key} className="block">
                        <span className="text-xs font-medium text-slate-600 mb-1 block">{f.label}{f.required && ' *'}</span>
                        {f.type === 'textarea' ? <textarea className="finp" data-testid={`form-${f.key}`} value={vals[f.key] || ''} onChange={e => setVals({ ...vals, [f.key]: e.target.value })} /> :
                         ['select', 'radio'].includes(f.type) ? (
                            <select className="finp" data-testid={`form-${f.key}`} value={vals[f.key] || ''} onChange={e => setVals({ ...vals, [f.key]: e.target.value })}>
                                <option value="">Select…</option>{(f.options || []).map(o => <option key={o} value={o}>{o}</option>)}
                            </select>
                         ) : <input type={f.type === 'number' ? 'number' : 'text'} className="finp" data-testid={`form-${f.key}`} value={vals[f.key] || ''} onChange={e => setVals({ ...vals, [f.key]: e.target.value })} />}
                    </label>
                ))}
            </div>
            <button onClick={submit} disabled={busy} className="fbtn mt-6" data-testid="submit-form">{busy ? 'Saving…' : 'Continue'}</button>
            <style>{`.finp{width:100%;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;font-size:14px;outline:none}.finp:focus{border-color:#4f46e5}.fbtn{background:#4f46e5;color:#fff;border-radius:8px;padding:11px 24px;font-weight:600;font-size:14px}.fbtn:hover{background:#4338ca}`}</style>
        </div>
    );
}

// ─────────────────────── Instructions + pre-test check ───────────────────────
function Instructions({ round, onBegin, onBack }) {
    const [busy, setBusy] = useState(false);
    const [checks, setChecks] = useState(null);
    const [checked, setChecked] = useState(false);
    const runCheck = () => {
        let storage = false;
        try { localStorage.setItem('__at_t', '1'); localStorage.removeItem('__at_t'); storage = true; } catch { storage = false; }
        const res = [
            { k: 'Browser scripting', ok: true },
            { k: 'Local storage (autosave)', ok: storage },
            { k: 'Screen-activity detection', ok: typeof document.hidden !== 'undefined' },
            { k: 'Internet connection', ok: navigator.onLine !== false },
            { k: 'Screen size', ok: window.innerWidth >= 360 },
        ];
        setChecks(res); setChecked(res.every(c => c.ok));
    };
    return (
        <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid="instructions-screen">
            <button onClick={onBack} className="text-xs text-slate-400 hover:text-slate-600 mb-3">← Back</button>
            <h2 className="text-lg font-bold text-slate-800 mb-1">Round {round.order}: {round.name}</h2>
            <p className="text-sm text-slate-500 mb-4">{round.duration_minutes} minutes · {round.max_questions} question{round.max_questions === 1 ? '' : 's'}</p>
            {round.instructions && <div className="text-sm text-slate-700 whitespace-pre-wrap bg-slate-50 rounded-lg p-4 mb-4">{round.instructions}</div>}
            {round.activity_enforcement && (
                <div className="bg-amber-50 border border-amber-200 rounded-lg p-4 mb-4 flex gap-3" data-testid="activity-warning">
                    <Warning size={20} className="text-amber-600 shrink-0 mt-0.5" />
                    <div className="text-sm text-amber-800">
                        <b>Screen-Activity Rule.</b> Keep the assessment window active. If you leave or switch away from the test screen for more than <b>{round.inactivity_threshold_seconds} seconds</b>, the round will be automatically submitted with your saved answers. The timer cannot be paused, and you cannot restart the round without admin approval.
                    </div>
                </div>
            )}
            <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 mb-5" data-testid="precheck-box">
                <div className="flex items-center justify-between">
                    <span className="text-sm font-medium text-slate-700">System compatibility check</span>
                    <button onClick={runCheck} data-testid="run-precheck" className="text-xs px-3 py-1.5 rounded-lg border border-slate-300 text-slate-600 bg-white">Run check</button>
                </div>
                {checks && <ul className="mt-3 space-y-1.5" data-testid="precheck-results">
                    {checks.map(c => (<li key={c.k} className="text-sm flex items-center gap-2">{c.ok ? <CheckCircle size={16} className="text-emerald-500" weight="fill" /> : <XCircle size={16} className="text-rose-500" weight="fill" />}<span className={c.ok ? 'text-slate-700' : 'text-rose-600'}>{c.k}</span></li>))}
                </ul>}
                <p className="text-xs text-slate-400 mt-2">This check does not start your timer.</p>
            </div>
            <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 mb-5 text-sm text-slate-600">
                Once you click <b>Begin Test</b>, the timer starts and cannot be paused. You have one attempt.
            </div>
            <button onClick={() => { setBusy(true); onBegin(); }} disabled={busy || !checked} className="fbtn" data-testid="begin-test">{busy ? 'Starting…' : (checked ? 'Begin Test' : 'Run the system check first')}</button>
            <style>{`.fbtn{background:#4f46e5;color:#fff;border-radius:8px;padding:11px 28px;font-weight:600;font-size:14px}.fbtn:hover{background:#4338ca}.fbtn:disabled{opacity:.5;cursor:not-allowed}`}</style>
        </div>
    );
}

// ─────────────────────── Test ───────────────────────
function TestScreen({ attempt, cax, onFinished }) {
    const [questions] = useState(attempt.questions);
    const [answers, setAnswers] = useState(() => {
        const m = {}; attempt.questions.forEach(q => { if (q.answer) m[q.q_id] = q.answer; }); return m;
    });
    const [idx, setIdx] = useState(0);
    const [remaining, setRemaining] = useState(attempt.remaining_seconds);
    const [saving, setSaving] = useState(false);
    const [confirmSubmit, setConfirmSubmit] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const aid = attempt.id;
    const roundId = attempt.round_id;
    const finishedRef = useRef(false);
    const pendingSave = useRef(Promise.resolve());
    const textTimer = useRef(null);
    const locked = submitting || finishedRef.current;

    const finalize = useCallback(async (res) => {
        if (finishedRef.current) return; finishedRef.current = true;
        // Recording is intentionally NOT stopped here — it must keep running into the
        // thank-you / next-round page (3s final capture or 5s continuation window).
        // ResultScreen owns stopping/finalizing the recording at the correct moment.
        try { const rr = await cax('get', `/candidate/rounds/${roundId}/result`); onFinished({ ...res, ...rr.data }); }
        catch { onFinished(res); }
    }, [onFinished, cax, roundId]);

    const loadResultAndFinish = useCallback(async () => {
        try { await cax('post', `/candidate/attempts/${aid}/submit`); } catch {}
        finalize({ status: 'submitted' });
    }, [aid, cax, finalize]);

    // countdown
    useEffect(() => {
        const t = setInterval(() => setRemaining(s => { if (s <= 1) { clearInterval(t); loadResultAndFinish(); return 0; } return s - 1; }), 1000);
        return () => clearInterval(t);
    }, [loadResultAndFinish]);

    // periodic re-sync with server deadline (authoritative)
    useEffect(() => {
        const t = setInterval(async () => {
            try { const g = await cax('get', `/candidate/attempts/${aid}`);
                if (g.data.status !== 'in_progress') finalize({ status: g.data.status });
                else setRemaining(g.data.remaining_seconds);
            } catch {}
        }, 20000);
        return () => clearInterval(t);
    }, [aid, cax, finalize]);

    // screen-activity detection
    useEffect(() => {
        if (!attempt.activity_enforced) return;
        const report = async (event) => {
            try { const r = await cax('post', `/candidate/attempts/${aid}/activity`, { event });
                if (r.data.auto_submitted) { toast.error('Round auto-submitted — you left the test screen.');
                    finalize({ status: 'auto_submitted_inactive' });
                }
            } catch {}
        };
        const onVis = () => report(document.hidden ? 'hidden' : 'visible');
        const onBlur = () => report('blur');
        const onFocus = () => report('focus');
        document.addEventListener('visibilitychange', onVis);
        window.addEventListener('blur', onBlur);
        window.addEventListener('focus', onFocus);
        return () => { document.removeEventListener('visibilitychange', onVis); window.removeEventListener('blur', onBlur); window.removeEventListener('focus', onFocus); };
    }, [aid, cax, attempt.activity_enforced, finalize]);

    const save = async (q_id, payload) => {
        setSaving(true);
        const p = cax('post', `/candidate/attempts/${aid}/answer`, { q_id, ...payload, client_ts: Date.now() })
            .catch((e) => { if (e.response?.status === 409) loadResultAndFinish(); })
            .finally(() => setSaving(false));
        pendingSave.current = p;
        return p;
    };
    const setMcq = (q, opt) => { if (locked) return; const a = { selected_option_id: opt }; setAnswers({ ...answers, [q.q_id]: a }); save(q.q_id, a); };
    const setText = (q, text) => {
        if (locked) return;
        setAnswers({ ...answers, [q.q_id]: { text } });
        if (textTimer.current) clearTimeout(textTimer.current);
        textTimer.current = setTimeout(() => save(q.q_id, { text }), 500);
    };
    const blurText = (q) => { if (locked) return; if (textTimer.current) clearTimeout(textTimer.current); const a = answers[q.q_id]; if (a) save(q.q_id, { text: a.text }); };

    // after submission begins, block Enter / keyboard-triggered duplicate submits
    useEffect(() => {
        if (!submitting) return;
        const onKey = (e) => { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); } };
        document.addEventListener('keydown', onKey, true);
        return () => document.removeEventListener('keydown', onKey, true);
    }, [submitting]);

    const submit = async () => {
        if (submitting || finishedRef.current) return;
        setSubmitting(true);
        if (textTimer.current) clearTimeout(textTimer.current);
        // flush the current question's text answer, then await any in-flight save
        if (q.type !== 'mcq' && answers[q.q_id]) { await save(q.q_id, { text: answers[q.q_id].text }); }
        try { await pendingSave.current; } catch {}
        // one idempotent submission request; recording keeps running into the result page
        try { await cax('post', `/candidate/attempts/${aid}/submit`); finalize({ status: 'submitted' }); }
        catch (e) { toast.error('Submit failed'); setSubmitting(false); }
    };

    const q = questions[idx];
    const answered = questions.filter(x => answers[x.q_id] && (answers[x.q_id].selected_option_id || answers[x.q_id].text)).length;
    const mm = String(Math.floor(remaining / 60)).padStart(2, '0');
    const ss = String(remaining % 60).padStart(2, '0');
    const lowTime = remaining <= 60;

    return (
        <div data-testid="test-screen">
            <div className="flex items-center justify-between mb-5 sticky top-0 bg-slate-50 py-2 z-10">
                <div className="text-sm text-slate-500">Question <b className="text-slate-800">{idx + 1}</b> of {questions.length} · {answered} answered</div>
                <div className={`flex items-center gap-2 font-mono font-semibold px-3 py-1.5 rounded-lg ${lowTime ? 'bg-rose-100 text-rose-700' : 'bg-slate-200 text-slate-700'}`} data-testid="timer">
                    <Clock size={16} /> {mm}:{ss}
                </div>
            </div>

            <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid="question-card">
                <div className="flex items-center justify-between mb-3">
                    <span className="text-xs font-semibold uppercase text-indigo-600">{q.category}</span>
                    <span className="text-xs text-slate-400 flex items-center gap-1">{saving ? <>Saving…</> : <><FloppyDisk size={13} /> Saved</>}</span>
                </div>
                <p className="text-base text-slate-800 mb-5" data-testid="question-text">{q.text}</p>
                {q.image_url && <img src={imgSrc(q.image_url)} alt="" className="max-h-56 rounded-lg mb-5 border border-slate-200" />}
                {q.type === 'mcq' ? (
                    <div className="space-y-2.5" data-testid="options">
                        {q.options.map(o => {
                            const sel = answers[q.q_id]?.selected_option_id === o.id;
                            return (
                                <button key={o.id} onClick={() => setMcq(q, o.id)} disabled={locked} data-testid={`option-${o.id}`}
                                    className={`w-full text-left px-4 py-3 rounded-lg border transition-colors flex items-center gap-3 disabled:opacity-60 disabled:cursor-not-allowed ${sel ? 'border-indigo-500 bg-indigo-50' : 'border-slate-200 hover:border-slate-300'}`}>
                                    <span className={`w-5 h-5 rounded-full border-2 shrink-0 ${sel ? 'border-indigo-500 bg-indigo-500' : 'border-slate-300'}`} />
                                    <span className="text-sm text-slate-700">{o.text}</span>
                                </button>
                            );
                        })}
                    </div>
                ) : (
                    q.type === 'long_text'
                        ? <textarea className="w-full border border-slate-300 rounded-lg p-3 text-sm outline-none focus:border-indigo-500 disabled:opacity-60 disabled:bg-slate-50" rows={5} disabled={locked} data-testid="text-answer" value={answers[q.q_id]?.text || ''} onChange={e => setText(q, e.target.value)} onBlur={() => blurText(q)} />
                        : <input className="w-full border border-slate-300 rounded-lg p-3 text-sm outline-none focus:border-indigo-500 disabled:opacity-60 disabled:bg-slate-50" disabled={locked} data-testid="text-answer" value={answers[q.q_id]?.text || ''} onChange={e => setText(q, e.target.value)} onBlur={() => blurText(q)} />
                )}
            </div>

            <div className="flex items-center justify-between mt-5">
                <button onClick={() => setIdx(i => Math.max(0, i - 1))} disabled={idx === 0 || locked} data-testid="prev-btn"
                    className="flex items-center gap-1 px-4 py-2.5 rounded-lg border border-slate-300 text-sm font-medium text-slate-600 disabled:opacity-40 bg-white"><CaretLeft size={15} /> Previous</button>
                {idx < questions.length - 1
                    ? <button onClick={() => setIdx(i => Math.min(questions.length - 1, i + 1))} disabled={locked} data-testid="next-btn" className="flex items-center gap-1 px-5 py-2.5 rounded-lg bg-slate-800 text-white text-sm font-medium disabled:opacity-40">Next <CaretRight size={15} /></button>
                    : <button onClick={() => setConfirmSubmit(true)} disabled={locked} data-testid="submit-test-btn" className="px-6 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50">Submit Test</button>}
            </div>

            {confirmSubmit && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
                    <div className="bg-white rounded-xl p-6 max-w-sm w-full" data-testid="confirm-submit">
                        <h3 className="font-semibold text-slate-800 mb-2">Review before submitting</h3>
                        <div className="flex gap-3 mb-3">
                            <div className="flex-1 bg-emerald-50 rounded-lg p-3 text-center"><div className="text-2xl font-bold text-emerald-700" data-testid="summary-answered">{answered}</div><div className="text-xs text-emerald-700">Answered</div></div>
                            <div className="flex-1 bg-rose-50 rounded-lg p-3 text-center"><div className="text-2xl font-bold text-rose-700" data-testid="summary-unanswered">{questions.length - answered}</div><div className="text-xs text-rose-700">Unanswered</div></div>
                        </div>
                        {questions.length - answered > 0 && <p className="text-xs text-slate-500 mb-4" data-testid="unanswered-list">Unanswered: {questions.map((x, i) => (answers[x.q_id] && (answers[x.q_id].selected_option_id || answers[x.q_id].text)) ? null : i + 1).filter(Boolean).join(', ')}</p>}
                        <p className="text-sm text-slate-500 mb-5">You cannot change answers after submitting.</p>
                        <div className="flex gap-3">
                            <button onClick={submit} disabled={submitting} data-testid="confirm-submit-yes" className="flex-1 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg font-medium text-sm disabled:opacity-60">{submitting ? 'Submitting…' : 'Submit'}</button>
                            <button onClick={() => setConfirmSubmit(false)} disabled={submitting} data-testid="keep-going-btn" className="px-5 py-2.5 bg-slate-100 hover:bg-slate-200 rounded-lg text-sm disabled:opacity-50 text-slate-700">Keep going</button>
                        </div>
                    </div>
                </div>
            )}

            {submitting && (
                <div className="fixed inset-0 z-[60] flex items-center justify-center bg-white/85 backdrop-blur-sm" data-testid="submitting-overlay">
                    <div className="text-center">
                        <div className="mx-auto mb-4 h-10 w-10 rounded-full border-4 border-slate-200 border-t-emerald-600 animate-spin" />
                        <p className="text-sm font-medium text-slate-700">Submitting your assessment…</p>
                        <p className="text-xs text-slate-500 mt-1">Please don't close this window. Recording continues until the confirmation page.</p>
                    </div>
                </div>
            )}
        </div>
    );
}

// ─────────────────────── Result (thank-you / next-round) ───────────────────────
function ResultScreen({ result, rec, recEnabled, onContinue }) {
    const [busy, setBusy] = useState(false);
    const stoppedRef = useRef(false);
    const hasNext = !!result.has_next_round;
    const windowSecs = hasNext ? 5 : 3;   // 5s next-round continuation window, else 3s final capture
    const [left, setLeft] = useState(recEnabled ? windowSecs : 0);

    const stopRecording = useCallback(async () => {
        if (!recEnabled || stoppedRef.current) return;
        stoppedRef.current = true;
        try { await rec.stop(false); } catch {}
    }, [recEnabled, rec]);

    // Keep capturing after the page has visibly rendered: 3 extra seconds on the final
    // thank-you page, or during the fixed 5-second next-round continuation window. Then
    // stop & finalize THIS round's recording. (Not exam time; does not start any timer.)
    useEffect(() => {
        if (!recEnabled) return;
        setLeft(windowSecs);
        const iv = setInterval(() => setLeft(s => (s > 1 ? s - 1 : 0)), 1000);
        const to = setTimeout(() => { clearInterval(iv); stopRecording(); }, windowSecs * 1000);
        return () => { clearInterval(iv); clearTimeout(to); };
    }, [recEnabled, windowSecs, stopRecording]);

    const go = async () => {
        setBusy(true);
        // continuing: close THIS round's recording now, then the next round opens a fresh,
        // separate recording session (permissions re-verified by the recording gate).
        await stopRecording();
        try { await onContinue(); } finally { setBusy(false); }
    };

    return (
        <div className="bg-white border border-slate-200 rounded-xl p-8 text-center" data-testid="result-screen">
            <CheckCircle size={56} className="mx-auto text-emerald-500 mb-4" weight="fill" />
            <h2 className="text-xl font-bold text-slate-800">{hasNext ? 'Round Complete' : 'Assessment Complete'}</h2>
            <p className="text-sm text-slate-600 mt-4 max-w-md mx-auto" data-testid="result-message">{result.message || 'Thank you for completing your assessment. Your responses have been submitted successfully.'}</p>
            {recEnabled && left > 0 && (
                <p className="text-xs text-slate-400 mt-3" data-testid="rec-window-note">
                    {hasNext ? `Recording continues — you have ${left}s to continue straight into the next round.` : `Finalizing your recording… (${left}s)`}
                </p>
            )}
            <div className="mt-8">
                {hasNext
                    ? <button onClick={go} disabled={busy} data-testid="continue-next-round" className="px-6 py-3 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg font-medium text-sm disabled:opacity-60">{busy ? 'Loading…' : (result.continue_label || 'Continue to Next Round')}</button>
                    : <button onClick={go} disabled={busy} data-testid="back-to-dashboard" className="px-6 py-3 bg-slate-800 hover:bg-slate-900 text-white rounded-lg font-medium text-sm disabled:opacity-60">{busy ? 'Loading…' : (result.final_label || 'Finish')}</button>}
            </div>
        </div>
    );
}

function RecordingGate({ roundId, rec, cax, onReady }) {
    const [consent, setConsent] = useState(false);
    const [busy, setBusy] = useState(false);
    const [perm, setPerm] = useState({ screen: null, camera: null, microphone: null });
    const [err, setErr] = useState('');

    const allow = async () => {
        setErr(''); setBusy(true);
        let screenStream, camStream;
        try {
            screenStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
            setPerm(p => ({ ...p, screen: true }));
        } catch { setPerm(p => ({ ...p, screen: false })); setErr('Screen sharing is mandatory. Please allow screen capture.'); setBusy(false); return; }
        try {
            camStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
            const hasAudio = camStream.getAudioTracks().length > 0;
            setPerm(p => ({ ...p, camera: true, microphone: hasAudio }));
            if (!hasAudio) throw new Error('no-mic');
        } catch {
            setPerm(p => ({ ...p, camera: false, microphone: false }));
            screenStream && screenStream.getTracks().forEach(t => t.stop());
            setErr('Camera and microphone are mandatory. Please allow both.'); setBusy(false); return;
        }
        const surface = (screenStream.getVideoTracks()[0]?.getSettings?.() || {}).displaySurface;
        try {
            await cax('post', '/candidate/recording/consent', { version: CONSENT_VERSION });
            const r = await cax('post', '/candidate/recording/session', {
                round_id: roundId, consent_version: CONSENT_VERSION,
                screen: true, camera: true, microphone: true, surface, mime_type: 'video/webm',
            });
            const sid = r.data.session_id;
            rec.begin(sid, [{ stream: screenStream, rtype: 'screen' }, { stream: camStream, rtype: 'camera' }]);
            // if the candidate stops screen share mid-session, report interruption
            screenStream.getVideoTracks()[0].onended = () => { cax('post', `/candidate/recording/${sid}/interrupt?track=screen&recovered=false`).catch(() => {}); };
            toast.success('Recording started');
            onReady();
        } catch (e) {
            [screenStream, camStream].forEach(s => s && s.getTracks().forEach(t => t.stop()));
            setErr(e.response?.data?.detail || 'Recording could not start. Please retry.'); setBusy(false);
        }
    };

    const Row = ({ ok, icon, label }) => (
        <div className="flex items-center gap-2 text-sm" data-testid={`perm-${label.toLowerCase().split(' ')[0]}`}>
            {ok === true ? <CheckCircle className="text-emerald-500" weight="fill" /> : ok === false ? <XCircle className="text-rose-500" weight="fill" /> : <span className="w-4 h-4 rounded-full border border-slate-300 inline-block" />}
            {icon}<span className={ok === true ? 'text-emerald-700' : ok === false ? 'text-rose-700' : 'text-slate-600'}>{label}</span>
        </div>
    );

    return (
        <div className="bg-white border border-slate-200 rounded-xl p-6 max-w-xl mx-auto" data-testid="recording-gate">
            <h2 className="text-lg font-bold text-slate-800 mb-2">Recording Permissions Required</h2>
            <div className="text-sm text-slate-600 space-y-1 mb-4">
                <p>This proctored assessment requires <b>screen</b>, <b>camera</b> and <b>microphone</b> recording.</p>
                <p>Recording begins <b>before</b> the registration form and continues throughout the assessment.</p>
                <p>Recordings are stored privately, accessible only to authorized administrators, and kept for 90 days.</p>
                <p>Stopping any required recording may automatically end a started assessment. Refusing permission prevents participation.</p>
            </div>
            <div className="grid grid-cols-3 gap-2 mb-4 p-3 bg-slate-50 rounded-lg">
                <Row ok={perm.screen} icon={<Monitor size={16} />} label="Screen share" />
                <Row ok={perm.camera} icon={<VideoCamera size={16} />} label="Camera video" />
                <Row ok={perm.microphone} icon={<Microphone size={16} />} label="Microphone audio" />
            </div>
            <label className="flex items-start gap-2 text-sm text-slate-700 mb-4 cursor-pointer">
                <input type="checkbox" className="mt-0.5" checked={consent} data-testid="recording-consent" onChange={e => setConsent(e.target.checked)} />
                <span>I understand and consent to mandatory screen, camera and microphone recording as described above.</span>
            </label>
            {err && <div className="mb-3 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded p-2.5" data-testid="recording-error">{err}</div>}
            <button onClick={allow} disabled={!consent || busy} data-testid="allow-recording-btn" className="w-full py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg font-medium text-sm disabled:opacity-50">
                {busy ? 'Starting recording…' : 'Allow Screen, Camera & Microphone'}
            </button>
            {err && <button onClick={allow} disabled={busy} data-testid="retry-recording-btn" className="w-full mt-2 py-2 bg-slate-100 hover:bg-slate-200 rounded-lg text-sm">Retry Permissions</button>}
        </div>
    );
}
