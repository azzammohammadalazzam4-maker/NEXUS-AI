import React, { useEffect, useState } from 'react';
import { useApp } from '../App';
import nexusApi from '../api/client';
import { Card, statsGrid, loading, errorState, emptyState, table, btn } from '../styles';

export default function Settings() {
  const { t, lang } = useApp();
  const [settings, setSettings] = useState<{
    home: string;
    db_path: string;
    log_level: string;
    api_host: string;
    api_port: number;
    default_mode: string;
    max_concurrent_subtasks: number;
    memory_encryption: boolean;
    allow_command_execution: boolean;
  } | null>(null);
  const [loadingSettings, setLoadingSettings] = useState(true);
  const [errorSettings, setErrorSettings] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    nexusApi.getSettings()
      .then(res => {
        if (!cancelled) {
          setSettings(res.data);
          setLoadingSettings(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setErrorSettings(err.response?.data?.detail || t('error'));
          setLoadingSettings(false);
        }
      });
    return () => { cancelled = true; };
  }, []);

  if (loadingSettings) return loading(t('loading'));
  if (errorSettings) return errorState(errorSettings);

  return (
    <Card>
      <h2>{t('settings')}</h2>
      <statsGrid>
        <div className="stat-card">
          <div className="label">{t('home')}</div>
          <div className="value" style={{ fontSize: '1rem' }}>{settings?.home || t('empty')}</div>
        </div>
        <div className="stat-card">
          <div className="label">{t('database')}</div>
          <div className="value" style={{ fontSize: '1rem' }}>{settings?.db_path || t('empty')}</div>
        </div>
        <div className="stat-card">
          <div className="label">{t('log_level')}</div>
          <div className="value" style={{ fontSize: '1rem' }}>{settings?.log_level || t('empty')}</div>
        </div>
        <div className="stat-card">
          <div className="label">{t('default_mode')}</div>
          <div className="value" style={{ fontSize: '1rem' }}>{settings?.default_mode || t('empty')}</div>
        </div>
      </statsGrid>
      <table className="table">
        <thead>
          <tr>
            <th>Setting</th>
            <th>Value</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{t('memory_encryption')}</td>
            <td>
              <span className={`badge badge-${settings?.memory_encryption ? 'success' : 'danger'}`}>
                {settings?.memory_encryption ? t('yes') : t('no')}
              </span>
            </td>
          </tr>
          <tr>
            <td>{t('command_execution')}</td>
            <td>
              <span className={`badge badge-${settings?.allow_command_execution ? 'success' : 'danger'}`}>
                {settings?.allow_command_execution ? t('yes') : t('no')}
              </span>
            </td>
          </tr>
          <tr>
            <td>{t('api_port')}</td>
            <td>{settings?.api_port}</td>
          </tr>
          <tr>
            <td>{t('max_concurrent_subtasks')}</td>
            <td>{settings?.max_concurrent_subtasks}</td>
          </tr>
        </tbody>
      </table>
    </Card>
  );
}