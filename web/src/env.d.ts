/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 更新文件的签名公钥，由 web/apk.py 在打包时写入 */
  readonly VITE_UPDATE_KEY: string
}
