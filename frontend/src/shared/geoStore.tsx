import { createContext, useContext, useState, type ReactNode } from 'react';

interface GeoStoreContextValue {
  focusedDraftId: string;
  setFocusedDraftId: (draftId: string) => void;
  notify: (msg: string) => void;
}

const GeoStoreContext = createContext<GeoStoreContextValue | null>(null);

export function GeoStoreProvider({
  notify,
  children,
}: {
  notify: (msg: string) => void;
  children: ReactNode;
}) {
  const [focusedDraftId, setFocusedDraftId] = useState('');
  return (
    <GeoStoreContext.Provider value={{ focusedDraftId, setFocusedDraftId, notify }}>
      {children}
    </GeoStoreContext.Provider>
  );
}

export function useGeoStore() {
  const ctx = useContext(GeoStoreContext);
  if (!ctx) throw new Error('useGeoStore must be used inside GeoStoreProvider');
  return ctx;
}
