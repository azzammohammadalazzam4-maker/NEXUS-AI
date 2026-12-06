import React from 'react';

export const loading = (text: string) => (
  <div className="loading">{text}</div>
);

export const errorState = (msg: string) => (
  <div className="error-msg">{msg}</div>
);

export const emptyState = (text: string) => (
  <div className="empty-state">{text}</div>
);

export const Card = ({ children }: { children: React.ReactNode }) => (
  <div className="card">{children}</div>
);

export const statsGrid = ({ children }: { children: React.ReactNode }) => (
  <div className="stats-grid">{children}</div>
);

export const table = ({ children }: { children: React.ReactNode }) => (
  <table className="table">{children}</table>
);

export const btn = ({ children, className, onClick }: { children: React.ReactNode; className?: string; onClick?: () => void }) => (
  <button className={`btn ${className || ''}`} onClick={onClick}>{children}</button>
);

export const formGroup = ({ children }: { children: React.ReactNode }) => (
  <div className="form-group">{children}</div>
);