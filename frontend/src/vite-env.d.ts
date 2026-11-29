/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" when running against the isolated preview database (shows the demo-data notice). */
  readonly VITE_BEANLOG_PREVIEW?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
