export default defineNuxtConfig({
  compatibilityDate: '2025-07-15',
  devtools: { enabled: false },
  devServer: {
    port: 3100,
  },
  css: ['~/assets/css/main.css'],
  runtimeConfig: {
    gatewayUrl: process.env.NUXT_GATEWAY_URL || process.env.GATEWAY_URL || 'http://127.0.0.1:8300',
  },
  nitro: {
    prerender: {
      routes: [
        '/games/mystery/leaderboard',
        '/games/kitchen/leaderboard',
        '/games/quiz/leaderboard',
      ],
    },
  },
  app: {
    head: {
      htmlAttrs: { lang: 'en' },
      charset: 'utf-8',
      viewport: 'width=device-width, initial-scale=1',
      title: 'AI Arcade',
      titleTemplate: '%s | AI Arcade',
    },
  },
})
