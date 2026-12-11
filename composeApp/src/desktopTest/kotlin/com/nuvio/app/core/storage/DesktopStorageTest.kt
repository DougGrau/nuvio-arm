package com.nuvio.app.core.storage

import java.nio.file.Files
import java.nio.file.attribute.FileTime
import java.nio.file.attribute.PosixFileAttributeView
import java.nio.file.attribute.PosixFilePermissions
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class DesktopStorageTest {
    @Test
    fun unavailable_cache_uses_a_new_private_directory() {
        val blocked = Files.createTempFile("desktop-cache-test", ".file")
        val first = DesktopStorage.createCacheDirectory(blocked)
        val second = DesktopStorage.createCacheDirectory(blocked)
        try {
            assertTrue(Files.isRegularFile(blocked))
            assertTrue(Files.isDirectory(first))
            assertNotEquals(first, second)
            if (Files.getFileAttributeView(first, PosixFileAttributeView::class.java) != null) {
                assertEquals(PosixFilePermissions.fromString("rwx------"), Files.getPosixFilePermissions(first))
            }
        } finally {
            Files.deleteIfExists(first)
            Files.deleteIfExists(second)
            Files.deleteIfExists(blocked)
        }
    }

    @Test
    fun unchanged_operations_do_not_rewrite_the_store() {
        val directory = Files.createTempDirectory("desktop-storage-test")
        val file = directory.resolve("preferences.properties")
        try {
            val store = DesktopStorage.Store(file)
            store.putString("key", "value")
            val sentinel = FileTime.fromMillis(1_000L)
            Files.setLastModifiedTime(file, sentinel)

            store.putString("key", "value")
            store.remove("missing")
            store.removeAll(listOf("also-missing"))

            assertEquals(sentinel, Files.getLastModifiedTime(file))

            store.putString("key", "updated")

            assertNotEquals(sentinel, Files.getLastModifiedTime(file))
        } finally {
            Files.deleteIfExists(file)
            Files.deleteIfExists(directory)
        }
    }
}
