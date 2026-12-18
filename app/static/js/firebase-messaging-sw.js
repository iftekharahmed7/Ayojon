
self.addEventListener("install", (event) => {
    event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
    event.waitUntil(clients.claim());
});

importScripts("https://www.gstatic.com/firebasejs/12.14.0/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/12.14.0/firebase-messaging-compat.js");

firebase.initializeApp({
    apiKey: "AIzaSyD7ppWfktzATB9VOSyRBA8_Owg6g5icLaQ",
    authDomain: "ayojon-7e930.firebaseapp.com",
    projectId: "ayojon-7e930",
    storageBucket: "ayojon-7e930.firebasestorage.app",
    messagingSenderId: "796921446807",
    appId: "1:796921446807:web:a473ec10e1822d7a9fc4d2",
    measurementId: "G-F8T8V7WS1H"
});

const messaging = firebase.messaging();

messaging.onBackgroundMessage((payload) => {
    const title = payload.data?.title || "Ayojon";
    const body = payload.data?.message || "";
    const link = payload.data?.link || "/";

    return self.registration.showNotification(title, {
        body,
        data: { link }
    });
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();

    const link = event.notification.data?.link || "/";
    const target = new URL(link, self.location.origin).href;

    event.waitUntil(clients.openWindow(target));
});
