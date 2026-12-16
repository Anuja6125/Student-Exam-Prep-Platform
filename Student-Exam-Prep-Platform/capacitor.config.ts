import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.sepp.examprep',
  appName: 'SEPP Exam Prep',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
  },
}

export default config
