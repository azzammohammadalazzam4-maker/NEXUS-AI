import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, table, btn } from '../styles';

export default function Tasks() {
  const { t, lang } = useApp();
  const [tasks, setTasks] = useState<{
    id: string;
    title: string;
    status: string;
    capability: string;
    created_at: string;
    output: string | null;
    error: string | null;
  }[]>([]);
  const [loadingTasks, setLoadingTasks] = useState(true);
  const [errorTasks, setErrorTasks] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState('');
  const [newGoal, setNewGoal] = useState('');

  useEffect(() => {
    let cancelled = false;
    nexusApi.listTasks()
      .then(res => {
        if (!cancelled) {
          setTasks(res.data);
          setLoadingTasks(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorTasks(err.response?.data?.detail || t('error'));
          setLoadingTasks(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  const handleCreate = async () => {
    if (!newTitle.trim()) return;
    try {
      const res = await nexusApi.createTask({ title: newTitle, goal: newGoal });
      setTasks(prev => [res.data, ...prev]);
      setNewTitle('');
      setNewGoal('');
    } catch (err: any) {
      setErrorTasks(err.response?.data?.detail || t('error'));
    }
  };

  const handleCancel = async (id: string) => {
    try {
      await nexusApi.cancelTask(id);
      setTasks(prev => prev.map(tsk => tsk.id === id ? { ...tsk, status: 'cancelled' } : tsk));
    } catch (err: any) {
      setErrorTasks(err.response?.data?.detail || t('error'));
    }
  };

  if (loadingTasks) return loading(t('loading'));
  if (errorTasks) return errorState(errorTasks);

  const empty = tasks.length === 0;
  if (empty) return emptyState(t('empty'));

  return (
    <Card>
      <h2>{t('tasks')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('tasks_count')}</div>
          <div className="value">{tasks.length}</div>
        </div>
      </statsGrid>

      <div style={{ marginBottom: '24px' }}>
        <input
          type="text"
          placeholder={t('title')}
          value={newTitle}
          onChange={e => setNewTitle(e.target.value)}
          style={{ width: '100%', padding: '10px 14px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: '8px', color: 'var(--text)', marginBottom: '8px' }}
        />
        <textarea
          placeholder={t('goal')}
          value={newGoal}
          onChange={e => setNewGoal(e.target.value)}
          style={{ width: '100%', padding: '10px 14px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: '8px', color: 'var(--text)', minHeight: '60px', resize: 'vertical' }}
        />
        <button className="btn btn-primary" onClick={handleCreate} style={{ marginTop: '8px' }}>
          {t('create')}
        </button>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>{t('title')}</th>
            <th>{t('status')}</th>
            <th>{t('capabilities')}</th>
            <th>{t('actions')}</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map(tsk => (
            <tr key={tsk.id}>
              <td>{tsk.title}</td>
              <td>
                <span className={`badge badge-${tsk.status === 'completed' ? 'success' : tsk.status === 'failed' ? 'danger' : tsk.status === 'running' ? 'warning' : 'info'}`}>
                  {tsk.status}
                </span>
              </td>
              <td>{tsk.capability}</td>
              <td>
                <button className="btn btn-sm btn-danger" onClick={() => handleCancel(tsk.id)}>
                  {t('cancel')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}