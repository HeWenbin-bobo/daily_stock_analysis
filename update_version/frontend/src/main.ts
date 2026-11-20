import { createApp } from 'vue'
import App from './App.vue'
import './styles/global.css'
import { installAuthExpiryGuard } from './utils/authExpiryGuard'

installAuthExpiryGuard()
createApp(App).mount('#app')
