/**
 * iter177 — Edit Applicant Information
 *
 * Admin-only. Lets an admin search any applicant by phone / email, review
 * their profile, and edit any of the editable fields. Shares the same
 * visual conventions as Manual OTP Verify / Manual Alerts / Candidate
 * Journey (page shell, back button, search cards, 2-column form rows).
 */
import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { ArrowLeft, UserCircleGear, PencilSimple, FloppyDisk, X } from '@phosphor-icons/react';
import ApplicantSearchCards from '../components/ApplicantSearchCards';
import { formatDateDDMMYYYY as fmtDate, formatTime12H as fmtTime } from '../utils/dateFormat';

const API = process.env.REACT_APP_BACKEND_URL;

// iter177.6 — Safely stringify API error details for toast. FastAPI's
// 422 body is `detail: [{type, loc, msg, input, url}, …]`; passing that
// array/object directly to toast.error renders it as a React child and
// crashes with `Minified React error #31`.
const toastErr = (err, fallback) => {
    const d = err?.response?.data?.detail;
    if (!d) return toast.error(fallback);
    if (typeof d === 'string') return toast.error(d);
    if (Array.isArray(d)) {
        const msgs = d.map(e => (e && typeof e === 'object' ? (e.msg || JSON.stringify(e)) : String(e))).join('; ');
        return toast.error(msgs || fallback);
    }
    if (typeof d === 'object') return toast.error(d.msg || JSON.stringify(d));
    return toast.error(String(d) || fallback);
};

const TIME_SLOTS = ['10:00 AM','10:30 AM','11:00 AM','11:30 AM','12:00 PM','12:30 PM','01:00 PM','01:30 PM','02:00 PM','02:30 PM','03:00 PM','03:30 PM','04:00 PM','04:30 PM','05:00 PM'];

function slotToHMS(label) {
    if (!label) return '';
    const m = label.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i);
    if (!m) return label;
    let h = parseInt(m[1], 10); const mn = m[2]; const p = m[3].toUpperCase();
    if (p === 'PM' && h !== 12) h += 12;
    if (p === 'AM' && h === 12) h = 0;
    return `${String(h).padStart(2,'0')}:${mn}:00`;
}
function hmsToSlot(hms) {
    if (!hms) return '';
    const [h, mn] = hms.split(':').map(Number);
    if (isNaN(h) || isNaN(mn)) return '';
    let hh = h; if (hh >= 1 && hh < 6) hh += 12;
    const p = hh >= 12 ? 'PM' : 'AM';
    const h12 = (hh % 12) || 12;
    const label = `${String(h12).padStart(2,'0')}:${String(mn).padStart(2,'0')} ${p}`;
    return TIME_SLOTS.includes(label) ? label : '';
}

// Compact 2-column form row. Static (text) or editable (via render prop).
function Field({ label, value, testid, render }) {
    return (
        <tr className="border-b border-[#ece9dc] last:border-b-0">
            <td className="px-5 py-2.5 text-[#6b7280] w-48 align-top text-sm">{label}</td>
            <td className="px-5 py-2.5 text-[#1a2332] font-medium text-sm" data-testid={testid}>
                {render ? render() : (value ?? '—')}
            </td>
        </tr>
    );
}

export default function EditApplicantInfo() {
    const navigate = useNavigate();
    const [query, setQuery] = useState('');
    const [applicant, setApplicant] = useState(null);
    const [loading, setLoading] = useState(false);
    const [editing, setEditing] = useState(false);
    const [saving, setSaving] = useState(false);
    const [form, setForm] = useState({});
    // iter177.3 — Job roles list for the Form Type dropdown. Loaded once
    // on mount and reused in edit mode.
    const [jobRoles, setJobRoles] = useState([]);
    // iter177.3 — Form Type options (College Placement / HR Referral / LinkedIn / …)
    const [formTypes, setFormTypes] = useState([]);

    useEffect(() => {
        axios.get(`${API}/api/bb/job-roles`, { params: { active_only: true }, withCredentials: true })
            .then(r => setJobRoles((r.data?.roles || []).map(x => x.name).filter(Boolean)))
            .catch(() => setJobRoles([]));
        axios.get(`${API}/api/bb/form-types`, { withCredentials: true })
            .then(r => setFormTypes((r.data?.form_types || []).map(x => x.name).filter(Boolean)))
            .catch(() => setFormTypes([]));
    }, []);

    const resetAll = () => { setQuery(''); setApplicant(null); setEditing(false); setForm({}); };

    const selectCard = async (card) => {
        // iter177.5 — Resolve the preview-card (email+phone pair from
        // /api/bb/manual/applicant/search, pipeline_data shape) to the
        // authoritative bb_registrations._id via an EXACT-match resolver.
        // The previous two-step search + array-scan fallback could pick
        // the wrong candidate when incidental digits in an email caused
        // the broader regex search to return another applicant first.
        setLoading(true);
        try {
            const rr = await axios.get(`${API}/api/bb/edit-applicant/resolve/by-contact`, {
                params: { email: card.email || '', phone: card.phone || '' },
                withCredentials: true,
            });
            const id = rr.data?.id;
            if (!id) { toast.error('Applicant not found in editable registrations'); return; }
            const r = await axios.get(`${API}/api/bb/edit-applicant/${id}`, { withCredentials: true });
            setApplicant(r.data);
            setEditing(false);
        } catch (e) { toastErr(e, 'Failed to load'); }
        finally { setLoading(false); }
    };

    const startEdit = () => {
        setEditing(true);
        setForm({
            name: applicant.name || '',
            phone: applicant.phone || '',
            email: applicant.email || '',
            age: applicant.age ?? '',
            college: applicant.college || '',
            location: applicant.location || '',
            state: applicant.state || '',
            year_of_graduation: applicant.year_of_graduation ?? '',
            degree: applicant.degree || '',
            course: applicant.course || '',
            job_role: applicant.job_role || '',
            form_type_name: applicant.form_type_name || '',
            status: applicant.status || '',
            schedule_date: (applicant.schedule_date || '').slice(0, 10),
            schedule_time: hmsToSlot(applicant.schedule_time || '') || applicant.schedule_time || '',
        });
    };
    const cancelEdit = () => { setEditing(false); setForm({}); };

    const save = async () => {
        setSaving(true);
        try {
            const payload = { ...form };
            // iter177.6 — Strip empty-string values for OPTIONAL fields so
            // Pydantic's `Optional[int]` (age, year_of_graduation) doesn't
            // 422 on `""`. Also convert the numeric fields to Number when
            // they actually carry a value.
            ['age', 'year_of_graduation'].forEach(k => {
                if (payload[k] === '' || payload[k] === null || payload[k] === undefined) {
                    delete payload[k];
                } else {
                    payload[k] = Number(payload[k]);
                    if (Number.isNaN(payload[k])) delete payload[k];
                }
            });
            // Convert slot label to HMS if it still looks like 'HH:MM AM/PM'
            if (payload.schedule_time && /^\d{1,2}:\d{2}\s*(AM|PM)$/i.test(payload.schedule_time)) {
                payload.schedule_time = slotToHMS(payload.schedule_time);
            }
            const r = await axios.put(`${API}/api/bb/edit-applicant/${applicant.id}`, payload, { withCredentials: true });
            toast.success(r.data?.message || 'Applicant information updated successfully.');
            // Refresh read-only view with the saved state.
            const rr = await axios.get(`${API}/api/bb/edit-applicant/${applicant.id}`, { withCredentials: true });
            setApplicant(rr.data);
            setEditing(false);
            setForm({});
        } catch (e) { toastErr(e, 'Save failed'); }
        finally { setSaving(false); }
    };

    const STATUSES = applicant?.allowed_statuses || ['Interview Not Scheduled', 'Interview Scheduled', 'Attended', 'Not Attended', 'Shortlisted', 'On Hold', 'Selected', 'Rejected'];

    return (
        <div className="min-h-screen" data-testid="edit-applicant-page">
            <header className="bg-[#faf9f1] border-b border-[#e5e3d8] px-6 lg:px-10 py-5">
                <div className="max-w-3xl mx-auto flex items-center gap-3 pl-12 lg:pl-0">
                    <button onClick={() => navigate('/home')} data-testid="back-btn" className="p-2 rounded-lg hover:bg-[#efede5]">
                        <ArrowLeft size={18} className="text-[#1a2332]" />
                    </button>
                    <div className="w-10 h-10 rounded-xl flex items-center justify-center bg-indigo-100">
                        <UserCircleGear size={22} weight="duotone" className="text-indigo-700" />
                    </div>
                    <div>
                        <h1 className="text-xl lg:text-2xl font-bold text-[#1a2332] tracking-tight">Edit Applicant Information</h1>
                        <p className="text-xs text-[#6b7280] mt-0.5">Search a candidate by phone or email, then edit their profile, status or schedule</p>
                    </div>
                </div>
            </header>

            <main className="max-w-3xl mx-auto px-6 lg:px-10 py-6 space-y-5">
                {/* Search */}
                {!applicant && (
                    <ApplicantSearchCards
                        value={query}
                        onChange={setQuery}
                        onSelect={selectCard}
                        onCancel={resetAll}
                        testIdPrefix="edit-applicant"
                        placeholder="Type name, email, or phone (min 2 chars)…"
                    />
                )}
                {loading && (
                    <div className="bg-[#fffdf7] border border-[#e5e3d8] rounded-2xl p-6 text-center text-sm text-[#6b7280]" data-testid="edit-applicant-loading">
                        Loading applicant…
                    </div>
                )}

                {applicant && (
                    <>
                        <button onClick={resetAll} data-testid="edit-applicant-back-to-search"
                            className="inline-flex items-center gap-2 text-sm font-semibold text-[#1d3a8a] hover:underline">
                            <ArrowLeft size={14} weight="bold" /> Back to search
                        </button>
                        <div className="bg-[#fffdf7] border border-[#e5e3d8] rounded-2xl overflow-hidden" data-testid="edit-applicant-card">
                            <div className="px-5 py-3 bg-[#faf9f1] border-b border-[#e5e3d8] text-sm font-semibold text-[#1a2332] flex items-center justify-between">
                                <span>{editing ? 'Edit Mode' : 'Applicant Information'}</span>
                                {editing && <span className="text-amber-700 text-xs">Unsaved changes</span>}
                            </div>
                            <table className="w-full">
                                <tbody>
                                    <Field label="Name" testid="ea-name" render={() => editing
                                        ? <input value={form.name || ''} onChange={e => setForm(s => ({ ...s, name: e.target.value }))} data-testid="ea-input-name" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.name || '—')} />
                                    <Field label="Phone Number" testid="ea-phone" render={() => editing
                                        ? <input value={form.phone || ''} onChange={e => setForm(s => ({ ...s, phone: e.target.value }))} data-testid="ea-input-phone" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.phone || '—')} />
                                    <Field label="Email" testid="ea-email" render={() => editing
                                        ? <input value={form.email || ''} onChange={e => setForm(s => ({ ...s, email: e.target.value }))} data-testid="ea-input-email" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.email || '—')} />
                                    <Field label="Age" testid="ea-age" render={() => editing
                                        ? <input type="number" value={form.age ?? ''} onChange={e => setForm(s => ({ ...s, age: e.target.value }))} data-testid="ea-input-age" className="w-32 bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.age ?? '—')} />
                                    <Field label="College" testid="ea-college" render={() => editing
                                        ? <input value={form.college || ''} onChange={e => setForm(s => ({ ...s, college: e.target.value }))} data-testid="ea-input-college" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.college || '—')} />
                                    <Field label="Location" testid="ea-location" render={() => editing
                                        ? <input value={form.location || ''} onChange={e => setForm(s => ({ ...s, location: e.target.value }))} data-testid="ea-input-location" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.location || '—')} />
                                    <Field label="State" testid="ea-state" render={() => editing
                                        ? <input value={form.state || ''} onChange={e => setForm(s => ({ ...s, state: e.target.value }))} data-testid="ea-input-state" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.state || '—')} />
                                    <Field label="Year of Graduation" testid="ea-yog" render={() => editing
                                        ? <input type="number" value={form.year_of_graduation ?? ''} onChange={e => setForm(s => ({ ...s, year_of_graduation: e.target.value }))} data-testid="ea-input-yog" className="w-32 bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.year_of_graduation ?? '—')} />
                                    <Field label="Degree" testid="ea-degree" render={() => editing
                                        ? <input value={form.degree || ''} onChange={e => setForm(s => ({ ...s, degree: e.target.value }))} data-testid="ea-input-degree" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.degree || '—')} />
                                    <Field label="Course" testid="ea-course" render={() => editing
                                        ? <input value={form.course || ''} onChange={e => setForm(s => ({ ...s, course: e.target.value }))} data-testid="ea-input-course" className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (applicant.course || '—')} />
                                    <Field label="Job Role" testid="ea-job-role" render={() => editing
                                        ? <select value={form.job_role || ''} onChange={e => setForm(s => ({ ...s, job_role: e.target.value }))}
                                            data-testid="ea-input-job-role"
                                            className="w-full bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm">
                                            {!applicant.job_role && <option value="">—</option>}
                                            {(jobRoles.includes(applicant.job_role) || !applicant.job_role ? jobRoles : [applicant.job_role, ...jobRoles]).map(r => (
                                                <option key={r} value={r}>{r}</option>
                                            ))}
                                          </select>
                                        : (applicant.job_role || '—')} />
                                    <Field label="Form Type" testid="ea-form-type" render={() => editing
                                        ? <select value={form.form_type_name || ''} onChange={e => setForm(s => ({ ...s, form_type_name: e.target.value }))}
                                            data-testid="ea-input-form-type"
                                            className="bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm">
                                            <option value="">—</option>
                                            {/* include current value even if it's no longer in bb_form_types */}
                                            {(formTypes.includes(applicant.form_type_name) || !applicant.form_type_name ? formTypes : [applicant.form_type_name, ...formTypes]).map(r => (
                                                <option key={r} value={r}>{r}</option>
                                            ))}
                                          </select>
                                        : (applicant.form_type_name || '—')} />
                                    <Field label="Status" testid="ea-status" render={() => editing
                                        ? <select value={form.status || ''} onChange={e => setForm(s => ({ ...s, status: e.target.value }))} data-testid="ea-input-status" className="bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm">
                                            {STATUSES.map(s => <option key={s} value={s}>{s}</option>)}
                                          </select>
                                        : (applicant.status || '—')} />
                                    <Field label="Scheduled Date" testid="ea-sdate" render={() => editing
                                        ? <input type="date" value={form.schedule_date || ''} onChange={e => setForm(s => ({ ...s, schedule_date: e.target.value }))} data-testid="ea-input-sdate" className="bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm" />
                                        : (fmtDate(applicant.schedule_date) || '—')} />
                                    <Field label="Scheduled Time" testid="ea-stime" render={() => editing
                                        ? <select value={form.schedule_time || ''} onChange={e => setForm(s => ({ ...s, schedule_time: e.target.value }))} data-testid="ea-input-stime" className="bg-white border border-[#e5e3d8] rounded px-2 py-1.5 text-sm">
                                            <option value="">—</option>
                                            {TIME_SLOTS.map(t => <option key={t} value={t}>{t}</option>)}
                                          </select>
                                        : (fmtTime(applicant.schedule_time) || '—')} />
                                </tbody>
                            </table>

                            <div className="px-5 py-4 border-t border-[#ece9dc] bg-[#faf9f1] flex flex-wrap gap-3">
                                {editing ? (
                                    <>
                                        <button onClick={save} disabled={saving} data-testid="ea-save-btn"
                                            className="px-5 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-sm flex items-center gap-2 disabled:opacity-60">
                                            <FloppyDisk size={16} weight="bold" /> {saving ? 'Saving…' : 'Save'}
                                        </button>
                                        <button onClick={cancelEdit} disabled={saving} data-testid="ea-cancel-edit-btn"
                                            className="px-5 py-2.5 rounded-lg border border-[#e5e3d8] bg-white text-[#1a2332] font-semibold text-sm hover:bg-[#efede5] flex items-center gap-2">
                                            <X size={14} weight="bold" /> Cancel
                                        </button>
                                    </>
                                ) : (
                                    <>
                                        <button onClick={startEdit} data-testid="ea-update-btn"
                                            className="px-5 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-sm flex items-center gap-2">
                                            <PencilSimple size={16} weight="bold" /> Update
                                        </button>
                                        <button onClick={resetAll} data-testid="ea-cancel-btn"
                                            className="px-5 py-2.5 rounded-lg border border-[#e5e3d8] bg-white text-[#1a2332] font-semibold text-sm hover:bg-[#efede5] flex items-center gap-2">
                                            <X size={14} weight="bold" /> Cancel
                                        </button>
                                    </>
                                )}
                            </div>
                        </div>
                    </>
                )}
            </main>
        </div>
    );
}
