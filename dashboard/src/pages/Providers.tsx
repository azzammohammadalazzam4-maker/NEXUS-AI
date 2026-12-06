import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, table, btn } from '../styles';

export default function Providers() {
  const { t, lang } = useApp();
  const [providers, setProviders] = useState<{ id: string; name: string; kind: string; enabled: boolean; models: number }[]>([]);
  const [loadingProviders, setLoadingProviders] = useState(true);
  const [errorProviders, setErrorProviders] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    nexusApi.listProviders()
      .then(res => {
        if (!cancelled) {
          setProviders(res.data);
          setLoadingProviders(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorProviders(err.response?.data?.detail || t('error'));
          setLoadingProviders(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  if (loadingProviders) return loading(t('loading'));
  if (errorProviders) return errorState(errorProviders);

  const empty = providers.length === 0;
  if (empty) return emptyState(t('empty'));

  return (
    <Card>
      <h2>{t('providers')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('providers_count')}</div>
          <div className="value">{providers.length}</div>
        </div>
      </statsGrid>
      <table className="table">
        <thead>
          <tr>
            <th>{t('name')}</th>
            <th>{t('kind')}</th>
            <th>{t('status')}</th>
            <th>{t('actions')}</th>
          </tr>
        </thead>
        <tbody>
          {providers.map(p => (
            <tr key={p.id}>
              <td>{p.name}</td>
              <td>{p.kind}</td>
              <td>
                <span className={`badge badge-${p.enabled ? 'success' : 'danger'}`}>
                  {p.enabled ? t('local') : t('cloud')}
                </span>
              </td>
              <td>
                <button className="btn btn-sm btn-ghost" onClick={() => console.log('test', p.id)}>
                  {t('test')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}