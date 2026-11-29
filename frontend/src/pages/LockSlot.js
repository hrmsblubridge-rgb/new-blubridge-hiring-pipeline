import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { ArrowLeft, Plus, Trash, X, Lock, LockOpen } from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;

export default function LockSlot() {
    const navigate = useNavigate();
    const [rows, setRows] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showAdd, setShowAdd] = useState(false);
    const [newDate, setNewDate] = useState('');
    const [confirmDeleteId, setConfirmDeleteId] = useState(null);
    const [working, setWorking] = useState(false);

    const fetchAll = useCallback(async () => {
        setLoading(true);
        try {
            const r = await axios.get(`${API}/api/bb/locked-dates`, { withCredentials: true });
            setRows(r.data.locked_dates || []);
        } catch {} finally { setLoading(false); }
    }, []);
    useEffect(() => { fetchAll(); const t = setInterval(fetchAll, 30000); return () => clearInterval(t); }, [fetchAll]);

    const addDate = async () => {
        if (!newDate) { toast.error('Please select a date'); return; }
        setWorking(true);
        try {
            await axios.post(`${API}/api/bb/locked-dates`, { date: newDate }, { withCredentials: true });
            toast.success('The selected date has been locked successfully. New interview bookings will not be permitted for this date.');
            setShowAdd(false); setNewDate(''); fetchAll();
        } catch (e) {
            toast.error(e.response?.data?.detail || 'Failed');
        } finally { setWorking(false); }
    };

    const toggle = async (row) => {
        setWorking(true);
        try {
            await axios.put(`${API}/api/bb/locked-dates/${row.id}`, { is_locked: !row.is_locked }, { withCredentials: true });
            toast.success(row.is_locked ? 'Unlocked' : 'Locked');
            fetchAll();
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        finally { setWorking(false); }
    };

    const doDelete = async () => {
        if (!confirmDeleteId) return;
        setWorking(true);
        try {
            await axios.delete(`${API}/api/bb/locked-dates/${confirmDeleteId}`, { withCredentials: true });
            toast.success('Deleted');
            setConfirmDeleteId(null); fetchAll();
        } catch (e) { toast.error(e.response?.data?.detail || 'Failed'); }
        finally { setWorking(false); }
    };

    const fmt = (d) => { try { const [y,m,da]=d.split('-'); return `${da}/${m}/${y}`; } catch { return d; } };

    return (
        <div className="min-h-screen bg-[#0a0a0a] text-white" data-testid="lock-slot-page">
            <header className="border-b border-zinc-800 px-8 py-5 flex items-center gap-4">
                <button onClick={() => window.history.length > 1 ? navigate(-1) : navigate('/home')} data-testid="back-btn" className="p-2 hover:bg-zinc-800"><ArrowLeft size={20} /></button>
                <h1 className="text-xl font-semibold tracking-tight">Lock Slot</h1>
                <button onClick={() => setShowAdd(true)} data-testid="add-locked-date-btn" className="ml-auto flex items-center gap-2 px-4 py-2 bg-orange-700 hover:bg-orange-600 text-sm font-medium"><Plus size={16} /> Add Locked Date</button>
            </header>
            <main className="max-w-3xl mx-auto px-6 py-8">
                {loading ? <div className="text-center py-20 text-zinc-500">Loading...</div> :
                 rows.length === 0 ? <div className="text-center py-20 text-zinc-600" data-testid="empty-state"><Lock size={48} className="mx-auto mb-4 text-zinc-700" /><p>No locked dates set.</p></div> :
                 <div className="space-y-3" data-testid="locked-dates-list">
                    {rows.map(r => (
                        <div key={r.id} className="bg-zinc-900 border border-zinc-800 px-5 py-4 flex flex-wrap items-center justify-between gap-3" data-testid={`locked-date-${r.id}`}>
                            <div className="min-w-0 flex-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                                <span className="font-medium whitespace-nowrap">{fmt(r.date)}</span>
                                <span className={`px-2 py-0.5 text-[10px] uppercase tracking-wide font-semibold rounded whitespace-nowrap ${r.is_locked ? 'bg-rose-100 text-rose-800 border border-rose-300' : 'bg-emerald-100 text-emerald-800 border border-emerald-300'}`} data-testid={`status-${r.id}`}>{r.is_locked ? 'Locked' : 'Unlocked'}</span>
                                <span className="text-xs text-zinc-500 whitespace-nowrap" data-testid={`count-${r.id}`}>Scheduled: <b className="text-zinc-300">{r.scheduled_count}</b></span>
                            </div>
                            <div className="flex gap-2 shrink-0 ml-auto">
                                <button onClick={() => toggle(r)} disabled={working} data-testid={`toggle-${r.id}`} className="px-3 py-2 text-xs font-semibold bg-zinc-800 hover:bg-zinc-700 flex items-center gap-1.5">{r.is_locked ? <><LockOpen size={14} /> Unlock</> : <><Lock size={14} /> Lock</>}</button>
                                <button onClick={() => setConfirmDeleteId(r.id)} data-testid={`delete-${r.id}`} className="p-2 text-zinc-500 hover:text-red-400 hover:bg-zinc-800"><Trash size={16} /></button>
                            </div>
                        </div>
                    ))}
                 </div>}
            </main>

            {showAdd && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" data-testid="add-modal">
                    <div className="bg-zinc-900 border border-zinc-700 w-full max-w-md mx-4 p-6 space-y-5">
                        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Add Locked Date</h2><button onClick={() => setShowAdd(false)} className="p-1 text-zinc-500 hover:text-white"><X size={20} /></button></div>
                        <div className="space-y-1.5"><label className="text-xs text-zinc-500 uppercase tracking-wider">Date</label>
                            <input type="date" value={newDate} onChange={e => setNewDate(e.target.value)} data-testid="new-date-input" className="w-full bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm focus:outline-none focus:border-zinc-500" /></div>
                        <div className="flex justify-end gap-3">
                            <button onClick={() => setShowAdd(false)} className="px-4 py-2 bg-zinc-800 hover:bg-zinc-700 text-sm">Cancel</button>
                            <button onClick={addDate} disabled={working} data-testid="save-locked-date-btn" className="px-4 py-2 bg-orange-700 hover:bg-orange-600 text-sm font-medium disabled:opacity-50">{working ? 'Saving…' : 'Lock Date'}</button>
                        </div>
                    </div>
                </div>
            )}

            {confirmDeleteId && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" data-testid="delete-confirm">
                    <div className="bg-zinc-900 border border-zinc-700 w-full max-w-md mx-4 p-6 space-y-5">
                        <h2 className="text-lg font-semibold">Delete Locked Date</h2>
                        <p className="text-sm text-zinc-300">Are you sure you want to delete this locked date entry? Deleting this entry will remove the manual booking restriction for this date. Existing interview schedules will not be affected.</p>
                        <div className="flex justify-end gap-3">
                            <button onClick={() => setConfirmDeleteId(null)} className="px-4 py-2 bg-zinc-800 hover:bg-zinc-700 text-sm">Cancel</button>
                            <button onClick={doDelete} disabled={working} data-testid="confirm-delete-btn" className="px-4 py-2 bg-rose-700 hover:bg-rose-600 text-sm font-medium disabled:opacity-50">{working ? 'Deleting…' : 'Confirm Delete'}</button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
