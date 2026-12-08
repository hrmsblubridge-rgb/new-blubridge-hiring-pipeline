import { useState, useEffect, useCallback, useMemo, useRef, Fragment } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import {
    ArrowLeft, Plus, PencilSimple, Trash, X, Check, CircleNotch,
    DownloadSimple, UploadSimple, ArrowsClockwise, FunnelSimple,
    Gear, ChartBar, CaretUp, CaretDown, ArrowCounterClockwise, Copy, Archive,
    IdentificationBadge, ClockCounterClockwise,
} from '@phosphor-icons/react';
import ProgressDialog from '../components/ProgressDialog';

const API = process.env.REACT_APP_BACKEND_URL;
const TS = `${API}/api/team-score`;
const ax = (m, p, body) => axios({ method: m, url: `${TS}${p}`, data: body, withCredentials: true });

const DEFAULT_FIELDS = [
    { key: 'email', label: 'Email ID', type: 'email' },
    { key: 'role', label: 'Role', type: 'text' },
    { key: 'joining_date', label: 'Joining Date', type: 'date' },
    { key: 'college', label: 'College', type: 'text' },
    { key: 'nirf_rank', label: 'NIRF Rank', type: 'text' },
    { key: 'degree', label: 'Degree', type: 'text' },
    { key: 'passing_year', label: 'Passing Year', type: 'text' },
    { key: 'linkedin_id', label: 'LinkedIn ID', type: 'url' },
];
const FIELD_TYPE_OPTIONS = [
    ['text', 'Single-line Text'], ['multiline', 'Multiline Text'], ['number', 'Number'],
    ['date', 'Date'], ['email', 'Email'], ['phone', 'Phone'], ['url', 'URL'],
    ['dropdown', 'Dropdown / Single Select'], ['multiselect', 'Multi-select'],
    ['yesno', 'Yes / No'], ['checkbox', 'Checkbox'],
];
const OPTION_TYPES = ['dropdown', 'multiselect'];

const fmtDate = (s) => {
    if (!s) return '–';
    const v = String(s).split('T')[0].split(' ')[0];
    const m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(v);
    return m ? `${m[3].padStart(2, '0')}-${m[2].padStart(2, '0')}-${m[1]}` : v;
};
const displayCustom = (field, val) => {
    if (val === undefined || val === null || val === '' || (Array.isArray(val) && !val.length)) return '–';
    if (field.type === 'multiselect') return (Array.isArray(val) ? val : [val]).join(', ');
    if (field.type === 'yesno') return String(val).toLowerCase() === 'yes' ? 'Yes' : 'No';
    if (field.type === 'checkbox') return val ? '✓' : '–';
    if (field.type === 'date') return fmtDate(val);
    return String(val);
};

export default function TeamScore() {
    const navigate = useNavigate();
    const [rounds, setRounds] = useState([]);       // active rounds for table/forms
    const [fields, setFields] = useState([]);       // active custom fields
    const [employees, setEmployees] = useState([]);
    const [filterOpts, setFilterOpts] = useState({});
    const [filters, setFilters] = useState({ search: '', team: '', employee_status: '', role: '' });
    const [loading, setLoading] = useState(false);
    const [showEmp, setShowEmp] = useState(false);
    const [editingEmp, setEditingEmp] = useState(null);
    const [showRounds, setShowRounds] = useState(false);
    const [showConfig, setShowConfig] = useState(false);
    const [statusModal, setStatusModal] = useState(null);
    const [deleteModal, setDeleteModal] = useState(null);
    const [detailId, setDetailId] = useState(null);
    const [showCompare, setShowCompare] = useState(false);
    const [progress, setProgress] = useState(null);
    const [selected, setSelected] = useState(() => new Set());
    const importRef = useRef();

    const PAGE_SIZES = [10, 25, 50, 100, 150];
    const [pageSize, setPageSize] = useState(25);
    const [page, setPage] = useState(1);

    const fetchAll = useCallback(async (f) => {
        const flt = f || filters;
        setLoading(true);
        try {
            const q = new URLSearchParams();
            if (flt.search) q.append('name', flt.search);
            if (flt.team) q.append('team', flt.team);
            if (flt.employee_status) q.append('employee_status', flt.employee_status);
            if (flt.role) q.append('role', flt.role);
            const [rR, rFi, rE, rFo] = await Promise.all([
                ax('get', '/rounds?status=active'),
                ax('get', '/fields?status=active'),
                ax('get', `/employees?${q.toString()}`),
                ax('get', '/filters').catch(() => ({ data: {} })),
            ]);
            setRounds(rR.data.rounds || []);
            setFields(rFi.data.fields || []);
            setEmployees(rE.data.employees || []);
            setFilterOpts(rFo.data || {});
            setPage(1);
        } catch (e) {
            toast.error(e.response?.data?.detail || 'Failed to load Team Score');
        }
        setLoading(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => { fetchAll(); }, [fetchAll]);

    const reload = () => fetchAll(filters);
    const applyFilters = () => fetchAll(filters);
    const resetFilters = () => { const c = { search: '', team: '', employee_status: '', role: '' }; setFilters(c); fetchAll(c); };

    const totalPages = Math.max(1, Math.ceil(employees.length / pageSize));
    const curPage = Math.min(page, totalPages);
    const paged = employees.slice((curPage - 1) * pageSize, curPage * pageSize);
    const tableFields = fields.filter(f => f.show_in_table !== false);
    const dateColsCount = useMemo(() => rounds.filter(r => r.require_attendance_date).length, [rounds]);

    const toggleSel = (id) => setSelected(p => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
    const toggleSelAll = (ids) => setSelected(p => {
        const all = ids.every(i => p.has(i)); const n = new Set(p);
        ids.forEach(i => all ? n.delete(i) : n.add(i)); return n;
    });

    const handleExport = async (fmt) => {
        setProgress({ title: 'Exporting…', message: `Preparing ${fmt.toUpperCase()}…`, variant: 'busy' });
        try {
            const q = new URLSearchParams({ fmt });
            const res = await axios.get(`${TS}/export?${q}`, { withCredentials: true, responseType: 'blob' });
            const url = URL.createObjectURL(res.data);
            const a = document.createElement('a'); a.href = url; a.download = `team_scores.${fmt}`; a.click();
            URL.revokeObjectURL(url);
        } catch (e) { toast.error('Export failed'); }
        setProgress(null);
    };
    const handleImport = async (e) => {
        const file = e.target.files[0]; if (!file) return;
        setProgress({ title: 'Importing…', message: `Uploading ${file.name}…`, variant: 'busy' });
        const fd = new FormData(); fd.append('file', file);
        try {
            const r = await axios.post(`${TS}/import`, fd, { withCredentials: true });
            toast.success(`Imported +${r.data.inserted || 0} / updated ${r.data.updated || 0}`);
            reload();
        } catch (err) { toast.error(err.response?.data?.detail || 'Import failed'); }
        setProgress(null); e.target.value = '';
    };
    const doToggleStatus = async (emp) => {
        const action = (emp.employee_status || 'active') === 'active' ? 'deactivate' : 'activate';
        try { await ax('post', `/employees/${emp.id}/${action}`); toast.success('Status updated'); setStatusModal(null); reload(); }
        catch (e) { toast.error('Failed'); }
    };
    const doDelete = async (emp) => {
        try { await ax('delete', `/employees/${emp.id}`); toast.success('Deleted'); setDeleteModal(null); setSelected(p => { const n = new Set(p); n.delete(emp.id); return n; }); reload(); }
        catch (e) { toast.error('Failed'); }
    };
    const compare = () => {
        if (selected.size < 2) return toast.message('Select at least two employees to compare');
        setShowCompare(true);
    };

    // Sticky column geometry (px): Select 44 | Status 84 | Actions 96 | Team 150 | Name 190
    const L = { sel: 0, status: 44, actions: 128, team: 224, name: 374 };
    const stick = (left, extra = '') => ({ position: 'sticky', left, zIndex: 5 }) && `sticky z-[5] ${extra}`;

    return (
        <div className="min-h-screen bg-slate-50 text-slate-800" data-testid="team-score-page">
            <div className="max-w-[1600px] mx-auto px-6 py-6 space-y-5">
                {/* Header */}
                <div className="flex items-center gap-3">
                    <button onClick={() => navigate(-1)} data-testid="ts-back" className="p-2 rounded-lg hover:bg-slate-200 text-slate-500"><ArrowLeft size={20} /></button>
                    <h1 className="text-3xl font-bold text-slate-900">Team Score</h1>
                </div>

                {/* Active Fields summary */}
                <div className="bg-white border border-slate-200 rounded-xl px-5 py-4 flex items-start justify-between gap-4" data-testid="ts-active-fields-bar">
                    <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 mb-2">
                            <span className="text-sm font-bold text-slate-900">Active Fields ({fields.length})</span>
                            <span className="text-xs text-slate-400">· visible in the table, forms and detail view</span>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            {fields.slice(0, 8).map(f => (
                                <span key={f.field_id} className="inline-flex items-center gap-1 text-xs bg-slate-100 border border-slate-200 rounded-full px-2.5 py-1 text-slate-600">{f.label}</span>
                            ))}
                            {fields.length > 8 && <span className="text-xs text-slate-400 px-2 py-1">+ {fields.length - 8} more</span>}
                            {fields.length === 0 && <span className="text-xs text-slate-400">No custom fields yet — add some in Configure Fields.</span>}
                        </div>
                    </div>
                    <button onClick={() => setShowConfig(true)} data-testid="ts-configure-fields-top"
                        className="shrink-0 inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-emerald-600 text-emerald-700 hover:bg-emerald-50 text-sm font-medium transition-colors">
                        <Gear size={16} />Configure Fields
                    </button>
                </div>

                {/* Filters */}
                <div className="bg-white border border-slate-200 rounded-xl px-5 py-4" data-testid="ts-filters">
                    <div className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
                        <div className="md:col-span-2">
                            <label className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Search</label>
                            <input value={filters.search} onChange={e => setFilters({ ...filters, search: e.target.value })}
                                onKeyDown={e => e.key === 'Enter' && applyFilters()}
                                data-testid="ts-search" placeholder="Search employees by name or email…"
                                className="w-full mt-1 bg-white border border-slate-300 rounded-lg h-10 px-3 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500/30 focus:border-emerald-500" />
                        </div>
                        <SelectFilter label="Team" testid="ts-filter-team" value={filters.team} onChange={v => setFilters({ ...filters, team: v })} opts={filterOpts.team} />
                        <SelectFilter label="Status" testid="ts-filter-status" value={filters.employee_status} onChange={v => setFilters({ ...filters, employee_status: v })} opts={['active', 'inactive']} />
                        <SelectFilter label="Role" testid="ts-filter-role" value={filters.role} onChange={v => setFilters({ ...filters, role: v })} opts={filterOpts.role} />
                    </div>
                    <div className="flex justify-end gap-2 mt-3">
                        <button onClick={applyFilters} data-testid="ts-apply" className="inline-flex items-center gap-1.5 h-9 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium"><FunnelSimple size={14} />Apply</button>
                        <button onClick={resetFilters} data-testid="ts-reset" className="inline-flex items-center gap-1.5 h-9 px-4 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm"><ArrowsClockwise size={14} />Reset</button>
                    </div>
                </div>

                {/* Action bar */}
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex gap-2 flex-wrap">
                        <input ref={importRef} type="file" accept=".csv,.xlsx,.xls" onChange={handleImport} className="hidden" data-testid="ts-import-input" />
                        <ActBtn onClick={() => importRef.current?.click()} testid="ts-import-btn" icon={<UploadSimple size={15} />} label="Import" />
                        <ActBtn onClick={() => handleExport('csv')} testid="ts-export-csv" icon={<DownloadSimple size={15} />} label="Export CSV" />
                        <ActBtn onClick={() => handleExport('xlsx')} testid="ts-export-xlsx" icon={<DownloadSimple size={15} />} label="Export XLSX" />
                    </div>
                    <div className="flex gap-2 flex-wrap items-center">
                        {selected.size > 0 && <span className="text-xs text-slate-500 mr-1" data-testid="ts-sel-count"><b className="text-slate-800">{selected.size}</b> selected</span>}
                        <button onClick={() => setShowConfig(true)} data-testid="ts-configure-fields" className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm font-medium"><Gear size={15} />Configure Employee Fields</button>
                        <button onClick={() => { setEditingEmp(null); setShowEmp(true); }} data-testid="ts-add-emp" className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium"><Plus size={15} />Add Employee</button>
                        <button onClick={() => setShowRounds(true)} data-testid="ts-add-round" className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-sky-600 hover:bg-sky-700 text-white text-sm font-medium"><Plus size={15} />Add Round</button>
                        <button onClick={compare} disabled={selected.size < 2} data-testid="ts-compare" className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-900 text-white disabled:bg-slate-200 disabled:text-slate-500 disabled:cursor-not-allowed text-sm font-medium transition-colors"><ChartBar size={15} />Compare Selected</button>
                    </div>
                </div>

                {/* Table */}
                <div className="bg-white border border-slate-200 rounded-xl overflow-auto max-h-[calc(100vh-330px)]" data-testid="ts-table-wrap">
                    <table className="text-sm border-separate border-spacing-0 w-full">
                        <thead>
                            <tr className="text-[11px] uppercase tracking-wide text-slate-500">
                                <ThFix left={L.sel} w="44px" testid="ts-th-select">
                                    <input type="checkbox" data-testid="ts-select-all" className="accent-emerald-600 cursor-pointer"
                                        checked={paged.length > 0 && paged.every(e => selected.has(e.id))}
                                        onChange={() => toggleSelAll(paged.map(e => e.id))} />
                                </ThFix>
                                <ThFix left={L.status} w="84px" testid="ts-th-status">Status</ThFix>
                                <ThFix left={L.actions} w="96px" testid="ts-th-actions">Actions</ThFix>
                                <ThFix left={L.team} w="150px" testid="ts-th-team">Team</ThFix>
                                <ThFix left={L.name} w="190px" divider testid="ts-th-name">Name</ThFix>
                                {tableFields.map(f => <th key={f.field_id} data-testid={`ts-th-field-${f.field_id}`} className="px-3 py-2.5 text-left font-semibold whitespace-nowrap bg-slate-50 border-b border-slate-200 sticky top-0 z-[3] min-w-[120px]">{f.label}</th>)}
                                {rounds.map(r => (
                                    <Fragment key={r.id}>
                                        {r.require_attendance_date && <th data-testid={`ts-th-round-date-${r.id}`} className="px-3 py-2.5 text-left font-semibold whitespace-nowrap bg-amber-50 border-b border-slate-200 sticky top-0 z-[3] min-w-[110px]">{r.round_name} Date</th>}
                                        <th data-testid={`ts-th-round-${r.id}`} className="px-3 py-2.5 text-left font-semibold whitespace-nowrap bg-slate-50 border-b border-slate-200 sticky top-0 z-[3] min-w-[100px]">{r.round_name} ({r.max_score})</th>
                                    </Fragment>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {loading && <tr><td colSpan={tableFields.length + rounds.length + dateColsCount + 5} className="text-center py-10 text-slate-400">Loading…</td></tr>}
                            {!loading && employees.length === 0 && <tr><td colSpan={tableFields.length + rounds.length + dateColsCount + 5} className="text-center py-10 text-slate-400">No employees match the current filters.</td></tr>}
                            {!loading && paged.map(e => {
                                const active = (e.employee_status || 'active') === 'active';
                                const sel = selected.has(e.id);
                                const cellBg = sel ? 'bg-emerald-50' : 'bg-white';
                                return (
                                    <tr key={e.id} data-testid={`ts-row-${e.id}`} onClick={() => setDetailId(e.id)} className="group hover:bg-slate-50 cursor-pointer">
                                        <TdFix left={L.sel} w="44px" bg={cellBg}>
                                            <input type="checkbox" checked={sel} onClick={ev => ev.stopPropagation()} onChange={() => toggleSel(e.id)} data-testid={`ts-row-select-${e.id}`} className="accent-emerald-600 cursor-pointer" aria-label={`Select ${e.name}`} />
                                        </TdFix>
                                        <TdFix left={L.status} w="84px" bg={cellBg}>
                                            <button onClick={(ev) => { ev.stopPropagation(); setStatusModal({ emp: e }); }} data-testid={`ts-status-${e.id}`} title={active ? 'Active' : 'Inactive'}
                                                className={`w-3.5 h-3.5 rounded-sm ${active ? 'bg-emerald-500' : 'bg-rose-500'}`} />
                                        </TdFix>
                                        <TdFix left={L.actions} w="96px" bg={cellBg}>
                                            <div className="flex items-center gap-1">
                                                <button onClick={(ev) => { ev.stopPropagation(); setEditingEmp(e); setShowEmp(true); }} data-testid={`ts-edit-${e.id}`} title="Edit" className="p-1.5 rounded-md text-sky-600 hover:bg-sky-50"><PencilSimple size={15} /></button>
                                                <button onClick={(ev) => { ev.stopPropagation(); setDeleteModal({ emp: e }); }} data-testid={`ts-delete-${e.id}`} title="Delete" className="p-1.5 rounded-md text-rose-500 hover:bg-rose-50"><Trash size={15} /></button>
                                            </div>
                                        </TdFix>
                                        <TdFix left={L.team} w="150px" bg={cellBg}><span className="text-slate-600">{e.team || '–'}</span></TdFix>
                                        <TdFix left={L.name} w="190px" divider bg={cellBg}><span className="font-medium text-slate-900">{e.name || '–'}</span></TdFix>
                                        {tableFields.map(f => <td key={f.field_id} data-testid={`ts-cell-${e.id}-${f.field_id}`} className="px-3 py-2.5 whitespace-nowrap border-b border-slate-100 text-slate-600">{displayCustom(f, (e.custom_fields || {})[f.field_id])}</td>)}
                                        {rounds.map(r => {
                                            const sc = (e.scores || {})[r.id];
                                            return (
                                                <Fragment key={r.id}>
                                                    {r.require_attendance_date && <td data-testid={`ts-cell-${e.id}-round-date-${r.id}`} className="px-3 py-2.5 whitespace-nowrap border-b border-slate-100 text-slate-600">{sc && sc.attendance_date ? fmtDate(sc.attendance_date) : 'N/A'}</td>}
                                                    <td data-testid={`ts-cell-${e.id}-round-${r.id}`} className="px-3 py-2.5 whitespace-nowrap border-b border-slate-100 text-slate-700">{sc && sc.score != null ? sc.score : '–'}</td>
                                                </Fragment>
                                            );
                                        })}
                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>

                {/* Pagination */}
                {!loading && employees.length > 0 && (
                    <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-slate-500" data-testid="ts-pagination">
                        <div className="flex items-center gap-2">
                            <span>Rows per page:</span>
                            <select value={pageSize} onChange={e => { setPageSize(Number(e.target.value)); setPage(1); }} data-testid="ts-page-size" className="bg-white border border-slate-300 rounded-md px-2 py-1">
                                {PAGE_SIZES.map(n => <option key={n} value={n}>{n}</option>)}
                            </select>
                            <span className="ml-3">{(curPage - 1) * pageSize + 1}–{Math.min(curPage * pageSize, employees.length)} of {employees.length}</span>
                        </div>
                        <div className="flex items-center gap-1">
                            <button disabled={curPage <= 1} onClick={() => setPage(curPage - 1)} data-testid="ts-page-prev" className="px-3 py-1 rounded-md border border-slate-300 disabled:opacity-40 hover:bg-slate-100">‹</button>
                            <span className="px-2" data-testid="ts-page-indicator">Page {curPage} / {totalPages}</span>
                            <button disabled={curPage >= totalPages} onClick={() => setPage(curPage + 1)} data-testid="ts-page-next" className="px-3 py-1 rounded-md border border-slate-300 disabled:opacity-40 hover:bg-slate-100">›</button>
                        </div>
                    </div>
                )}
            </div>

            {showEmp && <EmployeeModal fields={fields} rounds={rounds} editing={editingEmp} onClose={() => { setShowEmp(false); setEditingEmp(null); }} onChanged={reload} />}
            {showRounds && <RoundsModal onClose={() => setShowRounds(false)} onChanged={reload} />}
            {showConfig && <ConfigureFieldsModal onClose={() => setShowConfig(false)} onChanged={reload} />}
            {statusModal && <StatusModal emp={statusModal.emp} onConfirm={() => doToggleStatus(statusModal.emp)} onClose={() => setStatusModal(null)} />}
            {deleteModal && <DeleteModal emp={deleteModal.emp} onConfirm={() => doDelete(deleteModal.emp)} onClose={() => setDeleteModal(null)} />}
            {detailId && <EmployeeDetailModal empId={detailId} onClose={() => setDetailId(null)} onEdit={(e) => { setDetailId(null); setEditingEmp(e); setShowEmp(true); }} />}
            {showCompare && <ComparisonModal initialIds={[...selected]} allEmployees={employees} onClose={() => setShowCompare(false)} />}
            <ProgressDialog open={!!progress} title={progress?.title || 'Working…'} message={progress?.message || 'Please wait…'} percent={progress?.percent} variant={progress?.variant || 'busy'} testId="ts-progress" />
        </div>
    );
}

// ─── small presentational helpers ───
const SelectFilter = ({ label, testid, value, onChange, opts }) => (
    <div>
        <label className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">{label}</label>
        <select value={value} onChange={e => onChange(e.target.value)} data-testid={testid}
            className="w-full mt-1 bg-white border border-slate-300 rounded-lg h-10 px-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500/30 focus:border-emerald-500">
            <option value="">All</option>
            {(opts || []).map(v => <option key={v} value={v}>{v}</option>)}
        </select>
    </div>
);
const ActBtn = ({ onClick, testid, icon, label }) => (
    <button onClick={onClick} data-testid={testid} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-sm">{icon}{label}</button>
);
const ThFix = ({ left, w, divider, testid, children }) => (
    <th data-testid={testid} style={{ left, width: w, minWidth: w }}
        className={`px-3 py-2.5 text-left font-semibold whitespace-nowrap bg-slate-50 border-b border-slate-200 sticky top-0 z-[6] ${divider ? 'shadow-[inset_-6px_0_6px_-6px_rgba(0,0,0,0.15)]' : ''}`}>{children}</th>
);
const TdFix = ({ left, w, divider, bg, children }) => (
    <td style={{ left, width: w, minWidth: w }}
        className={`px-3 py-2.5 whitespace-nowrap border-b border-slate-100 sticky z-[4] ${bg} group-hover:bg-slate-50 ${divider ? 'shadow-[inset_-6px_0_6px_-6px_rgba(0,0,0,0.12)]' : ''}`}>{children}</td>
);

// ─────────────────────── Multi-employee Comparison (Stage 4) ───────────────────────
const CMP_COLORS = ['bg-emerald-500', 'bg-sky-500', 'bg-amber-500', 'bg-violet-500', 'bg-rose-500', 'bg-teal-500'];
const CMP_TEXT = ['text-emerald-600', 'text-sky-600', 'text-amber-600', 'text-violet-600', 'text-rose-600', 'text-teal-600'];

function ComparisonModal({ initialIds, allEmployees, onClose }) {
    const [ids, setIds] = useState(() => [...initialIds]);
    const [data, setData] = useState(null);
    const [mode, setMode] = useState('raw'); // raw | normalized
    const [loading, setLoading] = useState(true);
    const [err, setErr] = useState('');

    useEffect(() => {
        if (ids.length < 2) { setData(null); setErr('Select at least two employees.'); setLoading(false); return; }
        let ok = true; setLoading(true); setErr('');
        ax('get', `/compare?employee_ids=${ids.join(',')}`)
            .then(r => { if (ok) setData(r.data); })
            .catch(e => { if (ok) setErr(e.response?.data?.detail || 'Failed to load comparison'); })
            .finally(() => { if (ok) setLoading(false); });
        return () => { ok = false; };
    }, [ids]);

    const empColor = (eid) => { const i = ids.indexOf(eid); return CMP_COLORS[i % CMP_COLORS.length]; };
    const addable = allEmployees.filter(e => !ids.includes(e.id));
    const empName = (eid) => (data?.employees.find(x => x.id === eid)?.name) || (allEmployees.find(x => x.id === eid)?.name) || eid;
    const cellRaw = (c) => c.score == null ? 'N/A' : `${c.score}/${c.max_score}`;
    const cellPct = (c) => c.percentage == null ? 'N/A' : `${c.percentage}%`;

    return (
        <Modal onClose={onClose} testid="ts-compare-modal" title={`Compare Employees (${ids.length})`} icon={<ChartBar size={18} />}
            right={<div className="flex items-center gap-1 bg-slate-100 rounded-lg p-1">
                <TabBtn on={mode === 'raw'} onClick={() => setMode('raw')} testid="ts-compare-mode-raw">Raw Scores</TabBtn>
                <TabBtn on={mode === 'normalized'} onClick={() => setMode('normalized')} testid="ts-compare-mode-normalized">Normalized %</TabBtn>
            </div>}
            footer={<button onClick={onClose} data-testid="ts-compare-close" className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Close</button>}>
            {/* add/remove */}
            <div className="flex items-center gap-2 mb-4 flex-wrap" data-testid="ts-compare-chips">
                {ids.map(eid => (
                    <span key={eid} className="inline-flex items-center gap-1.5 text-sm bg-slate-100 border border-slate-200 rounded-full pl-2.5 pr-1.5 py-1">
                        <span className={`w-2.5 h-2.5 rounded-full ${empColor(eid)}`} />{empName(eid)}
                        {ids.length > 2 && <button onClick={() => setIds(ids.filter(x => x !== eid))} data-testid={`ts-compare-remove-${eid}`} className="text-slate-400 hover:text-rose-500"><X size={14} /></button>}
                    </span>
                ))}
                {addable.length > 0 && (
                    <select value="" onChange={e => e.target.value && setIds([...ids, e.target.value])} data-testid="ts-compare-add" className="bg-white border border-slate-300 rounded-full h-8 px-3 text-sm text-slate-500">
                        <option value="">+ Add employee…</option>
                        {addable.map(e => <option key={e.id} value={e.id}>{e.name}{e.team ? ` · ${e.team}` : ''}</option>)}
                    </select>
                )}
            </div>

            {loading && <div className="py-10 text-center text-slate-400">Loading comparison…</div>}
            {!loading && err && <div className="py-10 text-center text-rose-500" data-testid="ts-compare-error">{err}</div>}
            {!loading && data && (
                <div className="space-y-6">
                    {/* summary cards */}
                    <div className="grid grid-cols-2 md:grid-cols-3 gap-3" data-testid="ts-compare-cards">
                        {data.employees.map((e, i) => (
                            <div key={e.id} className="border border-slate-200 rounded-xl p-3" data-testid={`ts-compare-card-${e.id}`}>
                                <div className="flex items-center gap-2 mb-2"><span className={`w-3 h-3 rounded-full ${CMP_COLORS[i % CMP_COLORS.length]}`} /><span className="font-semibold text-slate-800 truncate">{e.name}</span></div>
                                <div className="text-xs text-slate-400 mb-2">{e.team || '—'} · {e.role || '—'}</div>
                                <div className="grid grid-cols-2 gap-1 text-center">
                                    <div><div className={`text-lg font-bold ${CMP_TEXT[i % CMP_TEXT.length]}`}>{e.avg_percentage != null ? `${e.avg_percentage}%` : 'N/A'}</div><div className="text-[10px] uppercase text-slate-400">Avg %</div></div>
                                    <div><div className="text-lg font-bold text-slate-700">{e.recorded_rounds}</div><div className="text-[10px] uppercase text-slate-400">Rounds</div></div>
                                </div>
                            </div>
                        ))}
                    </div>

                    {/* ranking / coverage note */}
                    {data.comparable
                        ? <div className="bg-emerald-50 border border-emerald-100 rounded-lg px-4 py-2.5 text-sm" data-testid="ts-compare-ranking">
                            <span className="font-semibold text-emerald-800">Ranking (same round coverage): </span>
                            {data.ranking.map((r, i) => <span key={r.id} className="text-emerald-700">{i > 0 && ' · '}{i + 1}. {r.name} ({r.avg_percentage}%)</span>)}
                          </div>
                        : <div className="bg-amber-50 border border-amber-100 rounded-lg px-4 py-2.5 text-sm text-amber-700" data-testid="ts-compare-no-ranking">Selected employees have different round coverage — an overall ranking is omitted to avoid a misleading comparison. Compare per-round or normalized values below.</div>}

                    {/* chart */}
                    <div data-testid="ts-compare-chart">
                        <h4 className="text-xs font-bold uppercase text-slate-400 mb-3">Round-wise {mode === 'raw' ? 'scores' : 'normalized %'}</h4>
                        <div className="space-y-4">
                            {data.rounds.map(r => (
                                <div key={r.round_id}>
                                    <div className="flex items-center gap-2 mb-1.5"><span className="text-sm font-medium text-slate-700">{r.round_name}</span>{r.status !== 'active' && <span className="text-[10px] uppercase bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded">{r.archived ? 'archived' : 'inactive'}</span>}</div>
                                    <div className="flex items-end gap-2 h-24 bg-slate-50 rounded-lg p-2">
                                        {r.cells.map((c, i) => {
                                            const na = c.score == null;
                                            const pct = na ? 0 : (mode === 'raw' ? (c.max_score ? (c.score / c.max_score) * 100 : 0) : c.percentage);
                                            return (
                                                <div key={c.employee_id} className="flex-1 flex flex-col items-center justify-end h-full" title={empName(c.employee_id)}>
                                                    {na
                                                        ? <span className="text-[10px] text-slate-300 mb-1" data-testid={`ts-compare-bar-na-${r.round_id}-${c.employee_id}`}>N/A</span>
                                                        : <>
                                                            <span className="text-[10px] text-slate-500 mb-0.5">{mode === 'raw' ? c.score : `${c.percentage}%`}</span>
                                                            <div className={`w-full rounded-t ${empColor(c.employee_id)}`} style={{ height: `${Math.max(2, Math.min(100, pct))}%` }} data-testid={`ts-compare-bar-${r.round_id}-${c.employee_id}`} />
                                                          </>}
                                                </div>
                                            );
                                        })}
                                    </div>
                                </div>
                            ))}
                            {data.rounds.length === 0 && <p className="text-sm text-slate-400">None of the selected employees has a recorded round score.</p>}
                        </div>
                    </div>

                    {/* detailed table */}
                    <div>
                        <h4 className="text-xs font-bold uppercase text-slate-400 mb-2">Detailed comparison</h4>
                        <div className="overflow-x-auto border border-slate-200 rounded-lg">
                            <table className="w-full text-sm" data-testid="ts-compare-table">
                                <thead><tr className="bg-slate-50 text-slate-500 text-xs uppercase">
                                    <th className="px-3 py-2 text-left font-semibold">Round</th>
                                    {ids.map((eid, i) => <th key={eid} className={`px-3 py-2 text-left font-semibold ${CMP_TEXT[i % CMP_TEXT.length]}`}>{empName(eid)}</th>)}
                                </tr></thead>
                                <tbody>
                                    {data.rounds.map(r => (
                                        <tr key={r.round_id} data-testid={`ts-compare-trow-${r.round_id}`} className="border-t border-slate-100">
                                            <td className="px-3 py-2 text-slate-700">{r.round_name}{r.status !== 'active' && <span className="ml-1 text-[10px] text-slate-400">({r.archived ? 'archived' : 'inactive'})</span>}</td>
                                            {r.cells.map(c => <td key={c.employee_id} className={`px-3 py-2 ${c.score == null ? 'text-slate-300' : 'text-slate-800 font-medium'}`}>{mode === 'raw' ? cellRaw(c) : cellPct(c)}{(r.require_attendance_date || c.attendance_date) && c.score != null && <div className="text-[10px] text-slate-400 font-normal" data-testid={`ts-compare-date-${r.round_id}-${c.employee_id}`}>{c.attendance_date ? fmtDate(c.attendance_date) : 'N/A'}</div>}</td>)}
                                        </tr>
                                    ))}
                                    <tr className="border-t-2 border-slate-200 bg-slate-50 font-semibold">
                                        <td className="px-3 py-2 text-slate-600">Average %</td>
                                        {ids.map(eid => { const e = data.employees.find(x => x.id === eid); return <td key={eid} className="px-3 py-2 text-slate-800">{e?.avg_percentage != null ? `${e.avg_percentage}%` : 'N/A'}</td>; })}
                                    </tr>
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            )}
        </Modal>
    );
}

// ─────────────────────── Employee Detail popup (Stage 3) ───────────────────────
function EmployeeDetailModal({ empId, onClose, onEdit }) {
    const [tab, setTab] = useState('overview');
    const [emp, setEmp] = useState(null);
    const [history, setHistory] = useState([]);
    const [allFields, setAllFields] = useState([]);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let ok = true;
        (async () => {
            try {
                const [d, h, f] = await Promise.all([
                    ax('get', `/employees/${empId}`),
                    ax('get', `/employees/${empId}/score-history`),
                    ax('get', '/fields'),
                ]);
                if (!ok) return;
                setEmp(d.data); setHistory(h.data.history || []); setAllFields(f.data.fields || []);
            } catch (e) { toast.error('Failed to load employee'); onClose(); }
            if (ok) setLoading(false);
        })();
        return () => { ok = false; };
    }, [empId, onClose]);

    const fieldMap = useMemo(() => Object.fromEntries(allFields.map(f => [f.field_id, f])), [allFields]);
    const cf = (emp?.custom_fields) || {};
    const activeFieldVals = allFields.filter(f => f.status === 'active');
    const historicalFieldVals = allFields.filter(f => f.status !== 'active' && cf[f.field_id] !== undefined && cf[f.field_id] !== '' && !(Array.isArray(cf[f.field_id]) && !cf[f.field_id].length));
    const active = emp && (emp.employee_status || 'active') === 'active';
    const histByRound = useMemo(() => {
        const m = {}; history.forEach(h => { (m[h.round_id] = m[h.round_id] || []).push(h); }); return m;
    }, [history]);

    const Tab = ({ id, label }) => (
        <button onClick={() => setTab(id)} data-testid={`ts-detail-tab-${id}`}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${tab === id ? 'border-emerald-600 text-emerald-700' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>{label}</button>
    );

    return (
        <Modal onClose={onClose} testid="ts-detail-modal" title={loading ? 'Loading…' : emp.name} icon={<IdentificationBadge size={18} />}
            right={!loading && <div className="flex items-center gap-3">
                <span className={`text-xs px-2 py-1 rounded-full ${active ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'}`} data-testid="ts-detail-status">{active ? 'Active' : 'Inactive'}</span>
                <button onClick={() => onEdit(emp)} data-testid="ts-detail-edit" className="inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg border border-sky-600 text-sky-700 hover:bg-sky-50"><PencilSimple size={14} />Edit</button>
            </div>}
            footer={<button onClick={onClose} data-testid="ts-detail-close" className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Close</button>}>
            {loading ? <div className="py-12 text-center text-slate-400">Loading…</div> : (
                <>
                    <div className="flex gap-1 border-b border-slate-200 mb-4">
                        <Tab id="overview" label="Overview" /><Tab id="fields" label="Field Values" />
                        <Tab id="scores" label="Round Scores" /><Tab id="analytics" label="Analytics" />
                    </div>

                    {tab === 'overview' && (
                        <div className="space-y-4" data-testid="ts-detail-overview">
                            <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                                <Stat label="Team" value={emp.team || '—'} />
                                <Stat label="Role" value={emp.role || '—'} />
                                <Stat label="Email" value={emp.email || '—'} />
                                <Stat label="College" value={emp.college || '—'} />
                                <Stat label="Joining Date" value={fmtDate(emp.joining_date)} />
                                <Stat label="Degree" value={emp.degree || '—'} />
                            </div>
                            <div className="grid grid-cols-2 gap-3">
                                <BigStat label="Avg %" value={emp.analytics.avg_percentage != null ? `${emp.analytics.avg_percentage}%` : 'N/A'} />
                                <BigStat label="Rounds Recorded" value={emp.analytics.recorded_rounds} />
                            </div>
                        </div>
                    )}

                    {tab === 'fields' && (
                        <div className="space-y-5" data-testid="ts-detail-fields">
                            <div>
                                <h4 className="text-xs font-bold uppercase text-slate-400 mb-2">Active Fields</h4>
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                                    {activeFieldVals.map(f => <KV key={f.field_id} k={f.label} v={displayCustom(f, cf[f.field_id])} empty={cf[f.field_id] === undefined || cf[f.field_id] === '' || cf[f.field_id] === null} />)}
                                    {activeFieldVals.length === 0 && <p className="text-sm text-slate-400">No active custom fields.</p>}
                                </div>
                            </div>
                            {historicalFieldVals.length > 0 && (
                                <div data-testid="ts-detail-historical-fields">
                                    <h4 className="text-xs font-bold uppercase text-slate-400 mb-2">Historical / Inactive Fields</h4>
                                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                                        {historicalFieldVals.map(f => <KV key={f.field_id} k={`${f.label} (${f.status})`} v={displayCustom(f, cf[f.field_id])} muted />)}
                                    </div>
                                </div>
                            )}
                        </div>
                    )}

                    {tab === 'scores' && (
                        <div className="space-y-2" data-testid="ts-detail-scores">
                            {emp.round_scores_detail.length === 0 && <p className="text-sm text-slate-400">No rounds recorded.</p>}
                            {emp.round_scores_detail.map(r => {
                                const recorded = r.score != null;
                                return (
                                    <div key={r.round_id} className="border border-slate-200 rounded-lg p-3" data-testid={`ts-detail-round-${r.round_id}`}>
                                        <div className="flex items-center justify-between">
                                            <div className="flex items-center gap-2">
                                                <span className="font-medium text-slate-800">{r.round_name}</span>
                                                {r.version && <span className="text-[10px] uppercase bg-indigo-100 text-indigo-600 px-1.5 py-0.5 rounded">v{r.version}</span>}
                                                {r.status !== 'active' && <span className="text-[10px] uppercase bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded">{r.status}</span>}
                                            </div>
                                            <div className="text-sm">
                                                {recorded
                                                    ? <span className="font-semibold text-slate-900">{r.score} / {r.max_score} <span className="text-emerald-600">({r.percentage}%)</span></span>
                                                    : <span className="text-slate-400 font-medium" data-testid={`ts-detail-na-${r.round_id}`}>N/A</span>}
                                            </div>
                                        </div>
                                        {(r.require_attendance_date || r.attendance_date) && (
                                            <div className="mt-1.5 text-xs text-slate-500" data-testid={`ts-detail-date-${r.round_id}`}>
                                                Attendance date: <span className={r.attendance_date ? 'text-slate-700 font-medium' : 'text-slate-400'}>{r.attendance_date ? fmtDate(r.attendance_date) : 'N/A'}</span>
                                            </div>
                                        )}
                                        {histByRound[r.round_id]?.length > 0 && (
                                            <div className="mt-2 pt-2 border-t border-slate-100 space-y-1" data-testid={`ts-detail-history-${r.round_id}`}>
                                                {histByRound[r.round_id].map((h, i) => (
                                                    <div key={i} className="text-xs text-slate-500 flex items-start gap-2">
                                                        <ClockCounterClockwise size={13} className="mt-0.5 shrink-0 text-slate-400" />
                                                        <span><b className="text-slate-700">{h.prev_score == null ? '—' : h.prev_score} → {h.new_score == null ? '—' : h.new_score}</b> · {h.reason || 'no reason'} · {h.editor} · {fmtDate(h.at)} <span className="text-slate-400">({h.kind})</span></span>
                                                    </div>
                                                ))}
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                        </div>
                    )}

                    {tab === 'analytics' && (
                        <div className="space-y-4" data-testid="ts-detail-analytics">
                            {emp.analytics.recorded_rounds === 0 ? (
                                <p className="text-sm text-slate-400 py-6 text-center">No recorded scores yet — analytics will appear once scores are entered.</p>
                            ) : (
                                <>
                                    <div className="flex items-center justify-between bg-slate-50 rounded-lg px-4 py-3 text-sm">
                                        <span className="text-slate-600">Employee average (recorded rounds)</span>
                                        <span className="font-bold text-emerald-700">{emp.analytics.avg_percentage}%</span>
                                    </div>
                                    {emp.team_comparison.team_avg_percentage != null && (
                                        <div className="flex items-center justify-between bg-slate-50 rounded-lg px-4 py-3 text-sm">
                                            <span className="text-slate-600">{emp.team_comparison.team} average ({emp.team_comparison.team_size_with_scores} with scores)</span>
                                            <span className="font-bold text-slate-700">{emp.team_comparison.team_avg_percentage}%</span>
                                        </div>
                                    )}
                                    <div>
                                        <h4 className="text-xs font-bold uppercase text-slate-400 mb-2">Round-wise: employee vs {emp.team_comparison.team || 'team'} avg</h4>
                                        <div className="space-y-2.5">
                                            {emp.team_comparison.per_round.map(pr => (
                                                <div key={pr.round_id} data-testid={`ts-detail-cmp-${pr.round_id}`}>
                                                    <div className="flex justify-between text-xs text-slate-500 mb-1"><span>{pr.round_name}</span><span>{pr.employee_percentage}% <span className="text-slate-400">vs {pr.team_avg_percentage ?? '—'}%</span></span></div>
                                                    <div className="h-2.5 bg-slate-100 rounded-full relative">
                                                        <div className="h-2.5 bg-emerald-500 rounded-full" style={{ width: `${Math.min(100, pr.employee_percentage)}%` }} />
                                                        {pr.team_avg_percentage != null && <div className="absolute top-[-2px] h-[14px] w-0.5 bg-slate-700" style={{ left: `${Math.min(100, pr.team_avg_percentage)}%` }} title={`Team avg ${pr.team_avg_percentage}%`} />}
                                                    </div>
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                    <p className="text-[11px] text-slate-400">{emp.team_comparison.basis} Coverage may differ between employees, so this is not a ranking.</p>
                                </>
                            )}
                        </div>
                    )}
                </>
            )}
        </Modal>
    );
}
const Stat = ({ label, value }) => (
    <div><div className="text-[11px] uppercase text-slate-400 font-semibold">{label}</div><div className="text-sm text-slate-800 mt-0.5 truncate" title={String(value)}>{value}</div></div>
);
const BigStat = ({ label, value }) => (
    <div className="bg-emerald-50 border border-emerald-100 rounded-lg px-4 py-3"><div className="text-[11px] uppercase text-emerald-600 font-semibold">{label}</div><div className="text-xl font-bold text-emerald-800 mt-0.5">{value}</div></div>
);
const KV = ({ k, v, empty, muted }) => (
    <div className={`flex justify-between gap-3 border-b border-slate-100 py-1.5 text-sm ${muted ? 'opacity-70' : ''}`}>
        <span className="text-slate-500">{k}</span>
        <span className={`font-medium ${empty ? 'text-slate-300' : 'text-slate-800'}`}>{empty ? 'Not Provided' : v}</span>
    </div>
);

// ─────────────────────── Employee Modal (dynamic) ───────────────────────
function EmployeeModal({ fields, rounds, editing, onClose, onChanged }) {
    const isEdit = !!editing;
    const [busy, setBusy] = useState(false);
    const [form, setForm] = useState(() => ({
        name: editing?.name || '', email: editing?.email || '', role: editing?.role || '',
        team: editing?.team || '', joining_date: editing?.joining_date || '', college: editing?.college || '',
        nirf_rank: editing?.nirf_rank || '', degree: editing?.degree || '', passing_year: editing?.passing_year || '',
        linkedin_id: editing?.linkedin_id || '', employee_status: editing?.employee_status || 'active',
    }));
    const [cf, setCf] = useState(() => ({ ...(editing?.custom_fields || {}) }));
    const [pairs, setPairs] = useState(() => {
        const s = editing?.scores || {};
        const list = Object.entries(s).filter(([, v]) => v && v.score != null).map(([rid, v]) => ({ round_id: rid, score: String(v.score), attendance_date: v.attendance_date || '' }));
        return list.length ? list : [{ round_id: '', score: '', attendance_date: '' }];
    });

    const setCustom = (fid, v) => setCf(p => ({ ...p, [fid]: v }));
    const used = pairs.map(p => p.round_id).filter(Boolean);
    const availRounds = (cur) => rounds.filter(r => !used.includes(r.id) || r.id === cur);

    const submit = async () => {
        if (!form.name.trim()) return toast.error('Name is required');
        for (const f of fields) {
            if (f.required) {
                const v = cf[f.field_id];
                if (v === undefined || v === '' || v === null || (Array.isArray(v) && !v.length)) return toast.error(`${f.label} is required`);
            }
        }
        const scores = pairs.filter(p => p.round_id && p.score !== '').map(p => ({ round_id: p.round_id, score: parseFloat(p.score), attendance_date: p.attendance_date || null }));
        for (const p of scores) {
            const r = rounds.find(x => x.id === p.round_id);
            if (r && (p.score < 0 || p.score > r.max_score)) return toast.error(`Score for ${r.round_name} must be 0–${r.max_score}`);
            if (r && r.require_attendance_date && !p.attendance_date) return toast.error(`Attendance date is required for ${r.round_name}`);
        }
        setBusy(true);
        try {
            const body = { ...form, custom_fields: cf, scores };
            if (isEdit) { await ax('put', `/employees/${editing.id}`, body); toast.success('Employee updated'); }
            else { await ax('post', '/employees', body); toast.success('Employee created'); }
            onChanged(); onClose();
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed to save'); }
        setBusy(false);
    };

    return (
        <Modal onClose={onClose} testid="ts-emp-modal" title={isEdit ? 'Edit Employee' : 'Add Employee'} icon={<Plus size={18} />}
            right={<div className="flex items-center gap-2 text-sm"><span className="text-slate-500">Status</span>
                <Toggle on={form.employee_status === 'active'} onToggle={() => setForm({ ...form, employee_status: form.employee_status === 'active' ? 'inactive' : 'active' })} testid="ts-emp-status" labelOn="Active" labelOff="Inactive" /></div>}
            footer={<>
                <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Cancel</button>
                <button onClick={submit} disabled={busy} data-testid="ts-emp-submit" className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium disabled:opacity-60">{busy && <CircleNotch size={15} className="animate-spin" />}{isEdit ? 'Save Changes' : 'Create Employee'}</button>
            </>}>
            <Section title="Default Employee Fields">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <Field label="Name" req><input value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} data-testid="ts-emp-name" className={inputCls} /></Field>
                    {DEFAULT_FIELDS.map(d => (
                        <Field key={d.key} label={d.label}>
                            <input value={form[d.key] || ''} onChange={e => setForm({ ...form, [d.key]: e.target.value })} type={d.type === 'date' ? 'date' : 'text'} data-testid={`ts-emp-${d.key}`} className={inputCls} />
                        </Field>
                    ))}
                    <Field label="Team"><input value={form.team} onChange={e => setForm({ ...form, team: e.target.value })} data-testid="ts-emp-team" className={inputCls} /></Field>
                </div>
            </Section>

            {fields.length > 0 && (
                <Section title="Custom Fields" hint="Managed centrally in Configure Fields">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {fields.map(f => (
                            <Field key={f.field_id} label={f.label} req={f.required}>
                                <CustomInput field={f} value={cf[f.field_id]} onChange={v => setCustom(f.field_id, v)} />
                            </Field>
                        ))}
                    </div>
                </Section>
            )}

            <Section title="Round Scores" hint="Rounds marked with a date require an attendance date when a score is entered" action={<button onClick={() => setPairs([...pairs, { round_id: '', score: '', attendance_date: '' }])} data-testid="ts-emp-add-round" className="inline-flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-md border border-emerald-600 text-emerald-700 hover:bg-emerald-50"><Plus size={12} />Add Round</button>}>
                <div className="space-y-2">
                    {pairs.map((p, i) => {
                        const r = rounds.find(x => x.id === p.round_id);
                        const needDate = !!r?.require_attendance_date;
                        return (
                            <div key={i} className="flex gap-2 items-center" data-testid={`ts-emp-score-row-${i}`}>
                                <select value={p.round_id} onChange={e => { const c = [...pairs]; c[i].round_id = e.target.value; setPairs(c); }} data-testid={`ts-emp-score-round-${i}`} className={`flex-1 min-w-0 ${inputCls}`}>
                                    <option value="">— select round —</option>
                                    {availRounds(p.round_id).map(r => <option key={r.id} value={r.id}>{r.round_name} (max {r.max_score}){r.require_attendance_date ? ' · date' : ''}</option>)}
                                </select>
                                {needDate && <input value={p.attendance_date || ''} onChange={e => { const c = [...pairs]; c[i].attendance_date = e.target.value; setPairs(c); }} type="date" title="Attendance date" data-testid={`ts-emp-score-date-${i}`} className={`w-40 shrink-0 ${inputCls.replace('w-full ', '')}`} />}
                                <input value={p.score} onChange={e => { const c = [...pairs]; c[i].score = e.target.value; setPairs(c); }} type="number" step="0.01" min={0} max={r?.max_score} placeholder="Score" data-testid={`ts-emp-score-val-${i}`} className={`w-28 shrink-0 ${inputCls.replace('w-full ', '')}`} />
                                {pairs.length > 1 && <button onClick={() => setPairs(pairs.filter((_, idx) => idx !== i))} className="text-rose-500 hover:text-rose-600"><X size={16} /></button>}
                            </div>
                        );
                    })}
                </div>
            </Section>
        </Modal>
    );
}

function CustomInput({ field, value, onChange }) {
    const t = field.type;
    if (t === 'multiline') return <textarea value={value || ''} onChange={e => onChange(e.target.value)} rows={2} className={inputCls} data-testid={`ts-cf-${field.field_id}`} />;
    if (t === 'number') return <input type="number" step="any" value={value ?? ''} onChange={e => onChange(e.target.value === '' ? '' : Number(e.target.value))} className={inputCls} data-testid={`ts-cf-${field.field_id}`} />;
    if (t === 'date') return <input type="date" value={value || ''} onChange={e => onChange(e.target.value)} className={inputCls} data-testid={`ts-cf-${field.field_id}`} />;
    if (t === 'yesno') return <select value={value || ''} onChange={e => onChange(e.target.value)} className={inputCls} data-testid={`ts-cf-${field.field_id}`}><option value="">—</option><option value="yes">Yes</option><option value="no">No</option></select>;
    if (t === 'checkbox') return <label className="inline-flex items-center gap-2 h-10"><input type="checkbox" checked={!!value} onChange={e => onChange(e.target.checked)} className="accent-emerald-600 w-4 h-4" data-testid={`ts-cf-${field.field_id}`} /><span className="text-sm text-slate-500">Yes</span></label>;
    if (t === 'dropdown') return <select value={value || ''} onChange={e => onChange(e.target.value)} className={inputCls} data-testid={`ts-cf-${field.field_id}`}><option value="">—</option>{(field.options || []).filter(o => o.active !== false).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select>;
    if (t === 'multiselect') {
        const arr = Array.isArray(value) ? value : [];
        return (
            <div className="flex flex-wrap gap-1.5 border border-slate-300 rounded-lg p-2" data-testid={`ts-cf-${field.field_id}`}>
                {(field.options || []).filter(o => o.active !== false).map(o => {
                    const on = arr.includes(o.value);
                    return <button key={o.value} type="button" onClick={() => onChange(on ? arr.filter(x => x !== o.value) : [...arr, o.value])}
                        className={`text-xs px-2 py-1 rounded-full border ${on ? 'bg-emerald-600 text-white border-emerald-600' : 'bg-white text-slate-600 border-slate-300'}`}>{o.label}</button>;
                })}
            </div>
        );
    }
    return <input value={value || ''} onChange={e => onChange(e.target.value)} className={inputCls} data-testid={`ts-cf-${field.field_id}`} />;
}

// ─────────────────────── Configure Fields Modal ───────────────────────
function ConfigureFieldsModal({ onClose, onChanged }) {
    const [tab, setTab] = useState('active');
    const [list, setList] = useState([]);
    const [editing, setEditing] = useState(null); // field being edited or {new}
    const load = useCallback(async () => {
        const r = await ax('get', '/fields');
        setList(r.data.fields || []);
    }, []);
    useEffect(() => { load(); }, [load]);

    const shown = list.filter(f => tab === 'archived' ? f.status === 'archived' : f.status !== 'archived');
    const setStatus = async (f, status) => { try { await ax('post', `/fields/${f.field_id}/status`, { status }); await load(); onChanged(); } catch (e) { toast.error('Failed'); } };
    const setShow = async (f, val) => { try { await ax('put', `/fields/${f.field_id}`, { show_in_table: val }); await load(); onChanged(); } catch (e) { toast.error('Failed'); } };
    const duplicate = async (f) => { try { await ax('post', `/fields/${f.field_id}/duplicate`); await load(); onChanged(); toast.success('Field duplicated'); } catch (e) { toast.error('Failed'); } };
    const move = async (idx, dir) => {
        const arr = [...shown]; const j = idx + dir; if (j < 0 || j >= arr.length) return;
        [arr[idx], arr[j]] = [arr[j], arr[idx]];
        try { await ax('post', '/fields/reorder', { order: arr.map(f => f.field_id) }); await load(); onChanged(); } catch (e) { toast.error('Failed'); }
    };

    return (
        <Modal onClose={onClose} testid="ts-config-modal" title="Configure Employee Fields" icon={<Gear size={18} />}
            footer={<button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Close</button>}>
            <div className="flex items-center justify-between mb-3">
                <div className="flex gap-1 bg-slate-100 rounded-lg p-1">
                    <TabBtn on={tab === 'active'} onClick={() => setTab('active')} testid="ts-config-tab-active">Active & Inactive</TabBtn>
                    <TabBtn on={tab === 'archived'} onClick={() => setTab('archived')} testid="ts-config-tab-archived">Archived</TabBtn>
                </div>
                {tab === 'active' && <button onClick={() => setEditing({ _new: true, label: '', type: 'text', required: false, options: [] })} data-testid="ts-config-add" className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm"><Plus size={15} />Add Field</button>}
            </div>

            {editing && <FieldEditor field={editing} onCancel={() => setEditing(null)} onSaved={async () => { setEditing(null); await load(); onChanged(); }} />}

            <div className="space-y-2">
                {shown.length === 0 && <p className="text-sm text-slate-400 py-6 text-center">No fields here yet.</p>}
                {shown.map((f, idx) => (
                    <div key={f.field_id} data-testid={`ts-config-row-${f.field_id}`} className="flex items-center gap-3 border border-slate-200 rounded-lg px-3 py-2.5 bg-white">
                        {tab === 'active' && <div className="flex flex-col">
                            <button onClick={() => move(idx, -1)} className="text-slate-400 hover:text-slate-700"><CaretUp size={12} /></button>
                            <button onClick={() => move(idx, 1)} className="text-slate-400 hover:text-slate-700"><CaretDown size={12} /></button>
                        </div>}
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-slate-800">{f.label}</span>
                                {f.required && <span className="text-[10px] uppercase bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded">Required</span>}
                                <span className="text-[10px] uppercase bg-slate-100 text-slate-500 px-1.5 py-0.5 rounded">{f.type}</span>
                                {f.status === 'inactive' && <span className="text-[10px] uppercase bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded">Inactive</span>}
                            </div>
                            <div className="text-xs text-slate-400 mt-0.5">{f.field_id}{OPTION_TYPES.includes(f.type) && f.options?.length ? ` · ${f.options.map(o => o.label).join(', ')}` : ''}</div>
                        </div>
                        {tab === 'active' ? (
                            <div className="flex items-center gap-2">
                                <span className="flex items-center gap-1 text-[10px] uppercase text-slate-400">Table<Toggle on={f.show_in_table !== false} onToggle={() => setShow(f, f.show_in_table === false)} testid={`ts-config-show-${f.field_id}`} /></span>
                                <span className="flex items-center gap-1 text-[10px] uppercase text-slate-400">Active<Toggle on={f.status === 'active'} onToggle={() => setStatus(f, f.status === 'active' ? 'inactive' : 'active')} testid={`ts-config-toggle-${f.field_id}`} /></span>
                                <IconBtn onClick={() => setEditing(f)} testid={`ts-config-edit-${f.field_id}`} title="Edit" className="text-sky-600 hover:bg-sky-50"><PencilSimple size={15} /></IconBtn>
                                <IconBtn onClick={() => duplicate(f)} testid={`ts-config-dup-${f.field_id}`} title="Duplicate" className="text-slate-500 hover:bg-slate-100"><Copy size={15} /></IconBtn>
                                <IconBtn onClick={() => setStatus(f, 'archived')} testid={`ts-config-archive-${f.field_id}`} title="Archive" className="text-rose-500 hover:bg-rose-50"><Archive size={15} /></IconBtn>
                            </div>
                        ) : (
                            <IconBtn onClick={() => setStatus(f, 'active')} testid={`ts-config-restore-${f.field_id}`} title="Restore" className="text-emerald-600 hover:bg-emerald-50"><ArrowCounterClockwise size={15} /></IconBtn>
                        )}
                    </div>
                ))}
            </div>
        </Modal>
    );
}

function FieldEditor({ field, onCancel, onSaved }) {
    const isNew = !!field._new;
    const [label, setLabel] = useState(field.label || '');
    const [type, setType] = useState(field.type || 'text');
    const [required, setRequired] = useState(!!field.required);
    const [showInTable, setShowInTable] = useState(field.show_in_table !== false);
    const [options, setOptions] = useState((field.options || []).map(o => o.label));
    const [busy, setBusy] = useState(false);
    const save = async () => {
        if (!label.trim()) return toast.error('Label required');
        setBusy(true);
        try {
            const opts = OPTION_TYPES.includes(type) ? options.map(o => o.trim()).filter(Boolean) : undefined;
            if (isNew) await ax('post', '/fields', { label, type, required, options: opts, show_in_table: showInTable });
            else await ax('put', `/fields/${field.field_id}`, { label, required, options: opts, type, show_in_table: showInTable });
            toast.success(isNew ? 'Field created' : 'Field updated');
            onSaved();
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        setBusy(false);
    };
    return (
        <div className="border border-emerald-200 bg-emerald-50/40 rounded-lg p-4 mb-3 space-y-3" data-testid="ts-field-editor">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <Field label="Field Label" req><input value={label} onChange={e => setLabel(e.target.value)} data-testid="ts-field-label" className={inputCls} /></Field>
                <Field label="Field Type"><select value={type} onChange={e => setType(e.target.value)} disabled={!isNew} data-testid="ts-field-type" className={`${inputCls} ${!isNew ? 'opacity-60' : ''}`}>{FIELD_TYPE_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
            </div>
            {OPTION_TYPES.includes(type) && (
                <Field label="Options (one per line)">
                    <textarea value={options.join('\n')} onChange={e => setOptions(e.target.value.split('\n'))} rows={3} data-testid="ts-field-options" className={inputCls} placeholder={'Referral\nCampus\nJob Portal'} />
                </Field>
            )}
            <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={required} onChange={e => setRequired(e.target.checked)} data-testid="ts-field-required" className="accent-emerald-600 w-4 h-4" />Required field</label>
            <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={showInTable} onChange={e => setShowInTable(e.target.checked)} data-testid="ts-field-show-in-table" className="accent-emerald-600 w-4 h-4" />Show in main table</label>
            <div className="flex justify-end gap-2">
                <button onClick={onCancel} className="px-3 py-1.5 rounded-lg border border-slate-300 hover:bg-white text-sm">Cancel</button>
                <button onClick={save} disabled={busy} data-testid="ts-field-save" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm disabled:opacity-60">{busy && <CircleNotch size={14} className="animate-spin" />}Save</button>
            </div>
        </div>
    );
}

// ─────────────────────── Rounds Modal (lifecycle) ───────────────────────
function RoundsModal({ onClose, onChanged }) {
    const [tab, setTab] = useState('active');
    const [list, setList] = useState([]);
    const [name, setName] = useState('');
    const [max, setMax] = useState('');
    const [desc, setDesc] = useState('');
    const [reqDate, setReqDate] = useState(false);
    const [editing, setEditing] = useState(null);
    const load = useCallback(async () => { const r = await ax('get', '/rounds'); setList(r.data.rounds || []); }, []);
    useEffect(() => { load(); }, [load]);

    const shown = list.filter(r => tab === 'archived' ? r.status === 'archived' : r.status !== 'archived');
    const reset = () => { setEditing(null); setName(''); setMax(''); setDesc(''); setReqDate(false); };
    const submit = async () => {
        if (!name.trim()) return toast.error('Round name required');
        try {
            if (editing) {
                await ax('put', `/rounds/${editing.id}`, { round_name: name, total_score: parseFloat(max) || 0, description: desc, require_attendance_date: reqDate });
                toast.success('Round updated' + ((parseFloat(max) !== editing.max_score || reqDate !== !!editing.require_attendance_date) ? ' (new version)' : ''));
            } else {
                await ax('post', '/rounds', { round_name: name, total_score: parseFloat(max) || 0, description: desc, require_attendance_date: reqDate });
                toast.success('Round created');
            }
            reset(); await load(); onChanged();
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
    };
    const setStatus = async (r, status) => { try { await ax('post', `/rounds/${r.id}/status`, { status }); await load(); onChanged(); } catch (e) { toast.error('Failed'); } };
    const duplicate = async (r) => { try { await ax('post', `/rounds/${r.id}/duplicate`); await load(); onChanged(); toast.success('Round duplicated'); } catch (e) { toast.error('Failed'); } };
    const move = async (idx, dir) => { const arr = [...shown]; const j = idx + dir; if (j < 0 || j >= arr.length) return; [arr[idx], arr[j]] = [arr[j], arr[idx]]; try { await ax('post', '/rounds/reorder', { order: arr.map(r => r.id) }); await load(); onChanged(); } catch (e) { toast.error('Failed'); } };

    return (
        <Modal onClose={onClose} testid="ts-rounds-modal" title="Team Score Rounds" icon={<ChartBar size={18} />}
            footer={<button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Close</button>}>
            <Section title={editing ? 'Edit Round' : 'Add New Round'}>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    <Field label="Round Name" req><input value={name} onChange={e => setName(e.target.value)} data-testid="ts-round-name" className={inputCls} /></Field>
                    <Field label="Maximum Score" req><input value={max} onChange={e => setMax(e.target.value)} type="number" step="0.01" data-testid="ts-round-max" className={inputCls} /></Field>
                    <Field label="Description"><input value={desc} onChange={e => setDesc(e.target.value)} data-testid="ts-round-desc" className={inputCls} /></Field>
                </div>
                {editing && <p className="text-xs text-amber-600 mt-2">Changing the maximum or the attendance-date setting creates a new version; past scores keep their original configuration.</p>}
                <label className="flex items-start gap-2 text-sm text-slate-700 mt-3" data-testid="ts-round-reqdate-wrap">
                    <input type="checkbox" checked={reqDate} onChange={e => setReqDate(e.target.checked)} data-testid="ts-round-reqdate" className="accent-emerald-600 w-4 h-4 mt-0.5" />
                    <span>Require Attendance Date<span className="block text-xs text-slate-400 font-normal">When enabled, an attendance date is required whenever a new score is recorded for this round.</span></span>
                </label>
                <div className="flex justify-end gap-2 mt-3">
                    {editing && <button onClick={reset} className="px-3 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Cancel</button>}
                    <button onClick={submit} data-testid="ts-round-submit" className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm">{editing ? 'Update Round' : 'Add Round'}</button>
                </div>
            </Section>

            <div className="flex gap-1 bg-slate-100 rounded-lg p-1 w-max mb-3">
                <TabBtn on={tab === 'active'} onClick={() => setTab('active')} testid="ts-rounds-tab-active">Active & Inactive</TabBtn>
                <TabBtn on={tab === 'archived'} onClick={() => setTab('archived')} testid="ts-rounds-tab-archived">Archived</TabBtn>
            </div>
            <div className="space-y-2">
                {shown.length === 0 && <p className="text-sm text-slate-400 py-6 text-center">No rounds here yet.</p>}
                {shown.map((r, idx) => (
                    <div key={r.id} data-testid={`ts-round-row-${r.id}`} className="flex items-center gap-3 border border-slate-200 rounded-lg px-3 py-2.5">
                        {tab === 'active' && <div className="flex flex-col">
                            <button onClick={() => move(idx, -1)} className="text-slate-400 hover:text-slate-700"><CaretUp size={12} /></button>
                            <button onClick={() => move(idx, 1)} className="text-slate-400 hover:text-slate-700"><CaretDown size={12} /></button>
                        </div>}
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-slate-800">{r.round_name}</span>
                                <span className="text-[10px] uppercase bg-slate-100 text-slate-500 px-1.5 py-0.5 rounded">max {r.max_score}</span>
                                {r.current_version > 1 && <span className="text-[10px] uppercase bg-indigo-100 text-indigo-600 px-1.5 py-0.5 rounded">v{r.current_version}</span>}
                                {r.require_attendance_date && <span className="text-[10px] uppercase bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded" data-testid={`ts-round-datebadge-${r.id}`}>Date</span>}
                                {r.status === 'inactive' && <span className="text-[10px] uppercase bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded">Inactive</span>}
                            </div>
                            {r.description && <div className="text-xs text-slate-400 mt-0.5">{r.description}</div>}
                        </div>
                        {tab === 'active' ? (
                            <div className="flex items-center gap-1">
                                <Toggle on={r.status === 'active'} onToggle={() => setStatus(r, r.status === 'active' ? 'inactive' : 'active')} testid={`ts-round-toggle-${r.id}`} />
                                <IconBtn onClick={() => { setEditing(r); setName(r.round_name); setMax(String(r.max_score)); setDesc(r.description || ''); setReqDate(!!r.require_attendance_date); }} testid={`ts-round-edit-${r.id}`} title="Edit" className="text-sky-600 hover:bg-sky-50"><PencilSimple size={15} /></IconBtn>
                                <IconBtn onClick={() => duplicate(r)} testid={`ts-round-dup-${r.id}`} title="Duplicate" className="text-slate-500 hover:bg-slate-100"><Copy size={15} /></IconBtn>
                                <IconBtn onClick={() => setStatus(r, 'archived')} testid={`ts-round-archive-${r.id}`} title="Archive" className="text-rose-500 hover:bg-rose-50"><Archive size={15} /></IconBtn>
                            </div>
                        ) : (
                            <IconBtn onClick={() => setStatus(r, 'active')} testid={`ts-round-restore-${r.id}`} title="Restore" className="text-emerald-600 hover:bg-emerald-50"><ArrowCounterClockwise size={15} /></IconBtn>
                        )}
                    </div>
                ))}
            </div>
        </Modal>
    );
}

// ─────────────────────── Confirm / status small modals ───────────────────────
function StatusModal({ emp, onConfirm, onClose }) {
    const active = (emp.employee_status || 'active') === 'active';
    return (
        <SmallModal testid="ts-status-modal" title={emp.name}>
            <p className="text-sm text-slate-600">Current status: <span className={active ? 'text-emerald-600 font-medium' : 'text-rose-600 font-medium'}>{active ? 'Active' : 'Inactive'}</span></p>
            <div className="flex justify-end gap-2 pt-2">
                <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Cancel</button>
                <button onClick={onConfirm} data-testid="ts-status-confirm" className={`px-4 py-2 rounded-lg text-white text-sm ${active ? 'bg-rose-600 hover:bg-rose-700' : 'bg-emerald-600 hover:bg-emerald-700'}`}>{active ? 'Deactivate' : 'Reactivate'}</button>
            </div>
        </SmallModal>
    );
}
function DeleteModal({ emp, onConfirm, onClose }) {
    return (
        <SmallModal testid="ts-delete-modal" title="Delete Employee?">
            <p className="text-sm text-slate-600">This permanently removes <b>{emp.name}</b>{emp.email ? ` (${emp.email})` : ''} from Team Score. This cannot be undone.</p>
            <div className="flex justify-end gap-2 pt-2">
                <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 text-sm">Cancel</button>
                <button onClick={onConfirm} data-testid="ts-delete-confirm" className="px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-sm">Delete</button>
            </div>
        </SmallModal>
    );
}

// ─── shared modal shells & inputs ───
const inputCls = 'w-full bg-white border border-slate-300 rounded-lg h-10 px-3 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500/30 focus:border-emerald-500';
const Field = ({ label, req, children }) => (
    <div><label className="text-xs font-medium text-slate-500 mb-1 block">{label}{req && <span className="text-rose-500 ml-0.5">*</span>}</label>{children}</div>
);
const Section = ({ title, hint, action, children }) => (
    <div className="mb-5">
        <div className="flex items-center justify-between mb-2"><div><span className="text-sm font-bold text-slate-800">{title}</span>{hint && <span className="text-xs text-slate-400 ml-2">{hint}</span>}</div>{action}</div>
        {children}
    </div>
);
const TabBtn = ({ on, onClick, testid, children }) => (
    <button onClick={onClick} data-testid={testid} className={`px-3 py-1.5 rounded-md text-sm font-medium ${on ? 'bg-white shadow text-slate-800' : 'text-slate-500'}`}>{children}</button>
);
const IconBtn = ({ onClick, testid, title, className, children }) => (
    <button onClick={onClick} data-testid={testid} title={title} className={`p-1.5 rounded-md ${className}`}>{children}</button>
);
const Toggle = ({ on, onToggle, testid, labelOn, labelOff }) => (
    <button onClick={onToggle} data-testid={testid} className="inline-flex items-center gap-2">
        <span className={`w-9 h-5 rounded-full transition-colors relative ${on ? 'bg-emerald-500' : 'bg-slate-300'}`}>
            <span className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-all ${on ? 'left-[18px]' : 'left-0.5'}`} />
        </span>
        {(labelOn || labelOff) && <span className="text-sm text-slate-600">{on ? labelOn : labelOff}</span>}
    </button>
);
function Modal({ onClose, testid, title, icon, right, footer, children }) {
    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-testid={testid}>
            <div className="bg-white rounded-2xl w-full max-w-3xl flex flex-col max-h-[92vh] shadow-2xl">
                <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 shrink-0">
                    <div className="flex items-center gap-2.5"><span className="text-emerald-600">{icon}</span><h2 className="text-lg font-bold text-slate-900">{title}</h2></div>
                    <div className="flex items-center gap-4">{right}<button onClick={onClose} className="text-slate-400 hover:text-slate-700"><X size={20} /></button></div>
                </div>
                <div className="flex-1 min-h-0 overflow-y-auto px-6 py-5">{children}</div>
                {footer && <div className="flex justify-end gap-2 px-6 py-4 border-t border-slate-200 shrink-0">{footer}</div>}
            </div>
        </div>
    );
}
function SmallModal({ testid, title, children }) {
    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-testid={testid}>
            <div className="bg-white rounded-2xl w-full max-w-sm p-6 space-y-3 shadow-2xl">
                <h2 className="text-lg font-bold text-slate-900">{title}</h2>
                {children}
            </div>
        </div>
    );
}
