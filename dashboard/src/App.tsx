import React, { useState, createContext, useContext } from 'react';
import { Routes, Route, Link, useLocation } from 'react-router-dom';
import Overview from './pages/Overview';
import Providers from './pages/Providers';
import Models from './pages/Models';
import Tasks from './pages/Tasks';
import Memory from './pages/Memory';
import Settings from './pages/Settings';

interface AppContextType {
  lang: 'en' | 'ar';
  setLang: (lang: 'en' | 'ar') => void;
  t: (key: string) => string;
}

const AppContext = createContext<AppContextType | null>(null);

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used within AppContext');
  return ctx;
}

const translations: Record<string, Record<string, string>> = {
  en: {
    overview: 'Overview',
    providers: 'Providers',
    models: 'Models',
    tasks: 'Tasks',
    memory: 'Memory',
    settings: 'Settings',
    language: 'Language',
    loading: 'Loading...',
    error: 'Error',
    empty: 'No data available',
    yes: 'Yes',
    no: 'No',
    never: 'Never',
    retry: 'Retry',
    status: 'Status',
    total: 'Total',
    completed: 'Completed',
    failed: 'Failed',
    running: 'Running',
    name: 'Name',
    kind: 'Kind',
    url: 'URL',
    actions: 'Actions',
    add: 'Add',
    remove: 'Remove',
    test: 'Test',
    discover: 'Discover Models',
    capabilities: 'Capabilities',
    availability: 'Availability',
    local: 'Local',
    cloud: 'Cloud',
    title: 'Title',
    goal: 'Goal',
    create: 'Create Task',
    cancel: 'Cancel',
    content: 'Content',
    tags: 'Tags',
    search: 'Search',
    delete: 'Delete',
    save: 'Save',
    home: 'Home',
    database: 'Database',
    log_level: 'Log Level',
    default_mode: 'Default Mode',
    memory_encryption: 'Memory Encryption',
    command_execution: 'Command Execution',
    providers_count: 'Providers',
    models_count: 'Models',
    tasks_count: 'Tasks',
    memory_entries: 'Memory Entries',
    circuit_breakers: 'Circuit Breakers',
    health: 'Health',
    version: 'Version',
    system_info: 'System Info',
    system_overview: 'System Overview',
  },
  ar: {
    overview: 'نظرة عامة',
    providers: 'الموفرون',
    models: 'النماذج',
    tasks: 'المهام',
    memory: 'الذاكرة',
    settings: 'الإعدادات',
    language: 'اللغة',
    loading: 'جاري التحميل...',
    error: 'خطأ',
    empty: 'لا توجد بيانات',
    yes: 'نعم',
    no: 'لا',
    never: 'أبداً',
    retry: 'إعادة المحاولة',
    status: 'الحالة',
    total: 'المجموع',
    completed: 'مكتمل',
    failed: 'فشل',
    running: 'قيد التشغيل',
    name: 'الاسم',
    kind: 'النوع',
    url: 'الرابط',
    actions: 'الإجراءات',
    add: 'إضافة',
    remove: 'إزالة',
    test: 'اختبار',
    discover: 'اكتشاف النماذج',
    capabilities: 'القدرات',
    availability: 'التوفر',
    local: 'محلي',
    cloud: 'سحابي',
    title: 'العنوان',
    goal: 'الهدف',
    create: 'إنشاء مهمة',
    cancel: 'إلغاء',
    content: 'المحتوى',
    tags: 'الوسوم',
    search: 'بحث',
    delete: 'حذف',
    save: 'حفظ',
    home: 'الرئيسية',
    database: 'قاعدة البيانات',
    log_level: 'مستوى السجل',
    default_mode: 'الوضع الافتراضي',
    memory_encryption: 'تشفير الذاكرة',
    command_execution: 'تنفيذ الأوامر',
    providers_count: 'الموفرون',
    models_count: 'النماذج',
    tasks_count: 'المهام',
    memory_entries: 'إدخالات الذاكرة',
    circuit_breakers: 'قواطع الدائرة',
    health: 'الصحة',
    version: 'الإصدار',
    system_info: 'معلومات النظام',
    system_overview: 'نظرة عامة على النظام',
  },
};

function App() {
  const [lang, setLang] = useState<'en' | 'ar'>('en');

  const t = (key: string) => translations[lang][key] || key;

  const dir = lang === 'ar' ? 'rtl' : 'ltr';

  const value: AppContextType = { lang, setLang, t };

  return (
    <AppContext.Provider value={value}>
      <div dir={dir} className="app-container">
        <aside className="sidebar">
          <div className="sidebar-header">
            <h1>NEXUS AI</h1>
            <div className="lang-switch">
              <button
                className={lang === 'en' ? 'active' : ''}
                onClick={() => setLang('en')}
              >
                EN
              </button>
              <button
                className={lang === 'ar' ? 'active' : ''}
                onClick={() => setLang('ar')}
              >
                AR
              </button>
            </div>
          </div>
          <nav className="sidebar-nav">
            <Link to="/" className={useLocation().pathname === '/' ? 'active' : ''}>
              {t('overview')}
            </Link>
            <Link to="/providers" className={useLocation().pathname === '/providers' ? 'active' : ''}>
              {t('providers')}
            </Link>
            <Link to="/models" className={useLocation().pathname === '/models' ? 'active' : ''}>
              {t('models')}
            </Link>
            <Link to="/tasks" className={useLocation().pathname === '/tasks' ? 'active' : ''}>
              {t('tasks')}
            </Link>
            <Link to="/memory" className={useLocation().pathname === '/memory' ? 'active' : ''}>
              {t('memory')}
            </Link>
            <Link to="/settings" className={useLocation().pathname === '/settings' ? 'active' : ''}>
              {t('settings')}
            </Link>
          </nav>
        </aside>
        <main className="main-content">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/providers" element={<Providers />} />
            <Route path="/models" element={<Models />} />
            <Route path="/tasks" element={<Tasks />} />
            <Route path="/memory" element={<Memory />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </main>
      </div>
    </AppContext.Provider>
  );
}

export default App;