package com.nuvio.app.core.concurrent

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class BoundedLruCacheTest {
    @Test
    fun evictsLeastRecentlyUsedEntryWhenFull() {
        val cache = BoundedLruCache<String, Int>(2)
        cache["a"] = 1
        cache["b"] = 2
        // Touch "a" so "b" becomes the least recently used entry.
        assertEquals(1, cache["a"])
        cache["c"] = 3

        assertNull(cache["b"])
        assertEquals(1, cache["a"])
        assertEquals(3, cache["c"])
    }

    @Test
    fun replacingExistingKeyUpdatesValueWithoutGrowing() {
        val cache = BoundedLruCache<String, String>(2)
        cache["a"] = "one"
        cache["b"] = "two"
        cache["a"] = "updated"
        cache["c"] = "three"

        assertEquals("updated", cache["a"])
        assertNull(cache["b"])
        assertEquals("three", cache["c"])
    }

    @Test
    fun removeAndClearDropEntries() {
        val cache = BoundedLruCache<Int, String>(3)
        cache[1] = "one"
        cache[2] = "two"
        assertEquals("one", cache.remove(1))
        assertEquals(listOf(2 to "two"), cache.entriesSnapshot())
        cache.clear()
        assertEquals(emptyList(), cache.entriesSnapshot())
    }
}
