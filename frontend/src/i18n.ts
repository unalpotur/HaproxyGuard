import { useSyncExternalStore } from 'react'
import dictionary from './tr.json'

const messages: Record<string, string> = dictionary
const listeners = new Set<() => void>()
let current = localStorage.getItem('hg_language') === 'tr' ? 'tr' : 'en'
document.documentElement.lang = current
export function language() { return current }
export function setLanguage(value: 'en' | 'tr') {
  current = value
  document.documentElement.lang = value
  localStorage.setItem('hg_language', value)
  listeners.forEach(listener => listener())
}
function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
export function useLanguage() { return useSyncExternalStore(subscribe, language) }
export function translate(key: string) {
  return current === 'tr' && Object.hasOwn(messages, key) ? messages[key] : key
}
export function local(en: string, tr: string) { return current === 'tr' ? tr : en }
export function locale() { return current === 'tr' ? 'tr-TR' : 'en-GB' }
