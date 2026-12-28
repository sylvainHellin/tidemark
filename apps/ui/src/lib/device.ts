/* Which Apple device this is. An iPad calls itself a Mac too (MacIntel), but has touch points. */
const mac = navigator.platform.startsWith('Mac')
export const onMac = mac && !navigator.maxTouchPoints
/** An iPhone or iPad, whatever the browser. */
export const onIos = /^iP(hone|ad|od)/.test(navigator.platform) || (mac && !onMac)
