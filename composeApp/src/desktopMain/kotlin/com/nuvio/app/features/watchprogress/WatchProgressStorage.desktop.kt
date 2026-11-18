package com.nuvio.app.features.watchprogress

import com.nuvio.app.core.storage.DesktopStorage

internal actual object WatchProgressStorage {
    private val store = DesktopStorage.store("nuvio_watch_progress")

    actual fun loadPayload(profileId: Int): String? =
        store.getString("watch_progress_$profileId")

    actual fun savePayload(profileId: Int, payload: String) {
        store.putString("watch_progress_$profileId", payload)
    }

    actual fun loadStremioImport(userId: String, profileId: Int): String? =
        DesktopStorage.store("nuvio_stremio_import").getString("import_${userId}_$profileId")
}
