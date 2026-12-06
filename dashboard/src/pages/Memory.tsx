import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, table, btn, formGroup } from '../styles';

export default function Memory() {
  const { t, lang } = useApp();
  const [entries, setEntries] = useState<{
    id: string;
    content: string;
    tags: string[];
    created_at: string;
    expires_at: string | null;
  }[]>([]);
  const [loadingEntries, setLoadingEntries] = useState(true);
  const [errorEntries, setErrorEntries] = useState<string | null>(null);
  const [newContent, setNewContent] = useState('');
  const [newTags, setNewTags] = useState('');

  useEffect(() => {
    let cancelled = false;
    nexusApi.listMemory()
      .then(res => {
        if (!cancelled) {
          setEntries(res.data);
          setLoadingEntries(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorEntries(err.response?.data?.detail || t('error'));
          setLoadingEntries(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  const handleAdd = async () => {
    if (!newContent.trim()) return;
    try {
      await nexusApi.addMemory(newContent, newTags.split(',').map(s => s.trim()).filter(s => s));
      setEntries(prev => [ ...prev, { id: Date.now().toString(), content: newContent, tags: newTags.split(',').map(s => s.trim()).filter(s => s), created_at: new Date().toISOString(), expires_at: null }]);
      setNewContent('');
      setNewTags('');
    } catch (err: any) {
      setErrorEntries(err.response?.data?.detail || t('error'));
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await nexusApi.deleteMemory(id);
      setEntries(prev => prev.filter(e => e.id !== id));
    } catch (err: any) {
      setErrorEntries(err.response?.data?.detail || t('error'));
    }
  };

  if (loadingEntries) return loading(t('loading'));
  if (errorEntries) return errorState(errorEntries);

  const empty = entries.length === 0;
  if (empty) return emptyState(t('empty'));

  return (
    <Card>
      <h2>{t('memory')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('memory_entries')}</div>
          <div className="value">{entries.length}</div>
        </div>
      </statsGrid>

      <div style={{ marginBottom: '24px' }}>
        <formGroup>
          <label>{t('content')}</label>
          <textarea
            value={newContent}
            onChange={e => setNewContent(e.target.value)}
            style={{ width: '100%', padding: '10px 14px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: '8px', color: 'var(--text)', minHeight: '80px', resize: 'vertical', fontFamily: 'var(--font)', fontSize: '0.9rem' }}
          />
        </formGroup>
        <formGroup>
          <label>{t('tags')}</label>
          <input
            value={newTags}
            onChange={e => setNewTags(e.target.value)}
            style={{ width: '100%', padding: '10px 14px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: '8px', color: 'var(--text)', fontFamily: 'var(--font)', fontSize: '0.9rem' }}
            placeholder={t('tags')}
          />
        </formGroup>
        <button className="btn btn-primary" onClick={handleAdd} style={{ marginTop: '8px' }}>
          {t('save')}
        </button>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>{t('content')}</th>
            <th>{t('tags')}</th>
            <th>{t('created')}</th>
            <th>{t('expires')}</th>
            <th>{t('actions')}</th>
          </tr>
        </thead>
        <tbody>
          {entries.map(e => (
            <tr key={e.id}>
              <td style={{ maxWidth: '300px' }}>{e.content}</td>
              <td>{e.tags.join(', ') || t('empty')}</td>
              <td>{e.created_at}</td>
              <td>{e.expires_at || t('never')}</td>
              <td>
                <button className="btn btn-sm btn-danger" onClick={() => handleDelete(e.id)}>
                  {t('delete')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}