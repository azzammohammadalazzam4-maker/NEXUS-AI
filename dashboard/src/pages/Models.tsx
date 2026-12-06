import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, table, btn } from '../styles';

export default function Models() {
  const { t, lang } = useApp();
  const [models, setModels] = useState<{
    id: string;
    provider_id: string;
    model_name: string;
    display_name: string;
    capabilities: string[];
    availability: string;
    is_local: boolean;
    params_billions: number | null;
  }[]>([]);
  const [loadingModels, setLoadingModels] = useState(true);
  const [errorModels, setErrorModels] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    nexusApi.listModels()
      .then(res => {
        if (!cancelled) {
          setModels(res.data);
          setLoadingModels(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorModels(err.response?.data?.detail || t('error'));
          setLoadingModels(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  if (loadingModels) return loading(t('loading'));
  if (errorModels) return errorState(errorModels);

  const empty = models.length === 0;
  if (empty) return emptyState(t('empty'));

  return (
    <Card>
      <h2>{t('models')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('models_count')}</div>
          <div className="value">{models.length}</div>
        </div>
      </statsGrid>
      <table className="table">
        <thead>
          <tr>
            <th>{t('name')}</th>
            <th>{t('capabilities')}</th>
            <th>{t('availability')}</th>
            <th>{t('local')}</th>
            <th>{t('params')}</th>
            <th>{t('actions')}</th>
          </tr>
        </thead>
        <tbody>
          {models.map(m => (
            <tr key={m.id}>
              <td>{m.display_name || m.model_name}</td>
              <td>{m.capabilities.join(', ') || t('empty')}</td>
              <td>
                <span className={`badge badge-${m.availability === 'available' ? 'success' : m.availability === 'unknown' ? 'info' : 'danger'}`}>
                  {m.availability}
                </span>
              </td>
              <td>
                <span className={`badge badge-${m.is_local ? 'success' : 'danger'}`}>
                  {m.is_local ? t('local') : t('cloud')}
                </span>
              </td>
              <td>{m.params_billions?.toString() ?? t('empty')}</td>
              <td>
                <button className="btn btn-sm btn-ghost" onClick={() => console.log('discover', m.id)}>
                  {t('discover')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}