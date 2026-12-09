import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './app/theme.css';
import './app/geo-ui.css';
import App from './App';
// 必须在 App 之后引入，用于统一各页面样式
import './app/polish.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
