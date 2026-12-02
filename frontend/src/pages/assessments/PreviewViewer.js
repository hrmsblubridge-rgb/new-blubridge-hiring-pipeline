import { useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import axios from 'axios';
import { Eye, Warning } from '@phosphor-icons/react';

const API = process.env.REACT_APP_BACKEND_URL;
const imgSrc = (u) => (!u ? '' : (u.startsWith('http') || u.startsWith('data:') ? u : `${API}${u}`));

export default function PreviewViewer() {
    const { token } = useParams();
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    useEffect(() => {
        axios.get(`${API}/api/assess/public/preview/${token}`)
            .then(r => setData(r.data))
            .catch(e => setError(e.response?.data?.detail || 'Preview unavailable'));
    }, [token]);

    if (error) return <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6 text-slate-600" data-testid="preview-error">{error}</div>;
    if (!data) return <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6 text-slate-500">Loading preview…</div>;
    const r = data.round;
    return (
        <div className="min-h-screen bg-slate-50 text-slate-900" data-testid="preview-viewer">
            <div className="bg-indigo-600 text-white text-center text-sm py-2 flex items-center justify-center gap-2" data-testid="preview-banner">
                <Eye size={16} weight="duotone" /> Preview mode — nothing is recorded and no attempt is created.
            </div>
            <main className="max-w-3xl mx-auto px-4 py-8">
                <h1 className="text-xl font-bold text-slate-800">{r.name}</h1>
                <p className="text-sm text-slate-500 mt-1 mb-4">{r.duration_minutes} minutes · {r.max_questions} questions</p>
                {r.instructions && <div className="text-sm text-slate-700 whitespace-pre-wrap bg-white border border-slate-200 rounded-lg p-4 mb-4">{r.instructions}</div>}
                {(data.warnings || []).length > 0 && <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 mb-4 text-sm text-amber-800 flex gap-2"><Warning size={18} /> {data.warnings.join('; ')}</div>}
                <div className="space-y-4">
                    {data.questions.map(q => (
                        <div key={q.q_id} className="bg-white border border-slate-200 rounded-xl p-5" data-testid={`preview-q-${q.number}`}>
                            <div className="text-xs font-semibold uppercase text-indigo-600 mb-2">{q.category}</div>
                            <p className="text-base text-slate-800 mb-3">{q.number}. {q.text}</p>
                            {q.image_url && <img src={imgSrc(q.image_url)} alt="" className="max-h-48 rounded-lg mb-3 border border-slate-200" />}
                            {q.type === 'mcq' ? (
                                <div className="space-y-2">{q.options.map(o => (
                                    <div key={o.id} className="px-4 py-2.5 rounded-lg border border-slate-200 text-sm text-slate-700">{o.text}</div>))}</div>
                            ) : <div className="border border-dashed border-slate-300 rounded-lg p-3 text-sm text-slate-400">Free-text answer</div>}
                        </div>
                    ))}
                </div>
            </main>
        </div>
    );
}
