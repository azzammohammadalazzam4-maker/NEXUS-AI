import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, btn, formGroup } from '../styles';

interface HealthStatus {
  status: string;
  version: string;
  providers: number;
  models: number;
  tasks_total: number;
}

export default function Overview() {
  const { t, lang } = useApp();
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [loadingHealth, setLoadingHealth] = useState(true);
  const [errorHealth, setErrorHealth] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    nexusApi.health()
      .then(res => {
        if (!cancelled) {
          setHealth(res.data);
          setLoadingHealth(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorHealth(err.response?.data?.detail || t('error'));
          setLoadingHealth(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  if (loadingHealth) return loading(t('loading'));
  if (errorHealth) return errorState(errorHealth);

  return (
    <Card>
      <h2>{t('health')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('providers_count')}</div>
          <div className="value">{health?.providers ?? 0}</div>
        </div>
        <div className="stat-card">
          <div className="label">{t('models_count')}</div>
          <div className="value">{health?.models ?? 0}</div>
        </div>
        <div className="stat-card">
          <div className="label">{t('tasks_count')}</div>
          <div className="value">{health?.tasks_total ?? 0}</div>
        </div>
      </statsGrid>
      <div className="table">
        <table>
          <thead>
            <tr>
              <th>{t('status')}</th>
              <th>{t('version')}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{health?.status || t('empty')}</td>
              <td>{health?.version || t('empty')}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  );
}