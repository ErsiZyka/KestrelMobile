package com.nuvio.app.core.concurrent

import kotlinx.atomicfu.locks.SynchronizedObject
import kotlinx.atomicfu.locks.synchronized

/**
 * Small thread-safe access-order LRU cache for process-lifetime metadata caches.
 * Eviction is bounded by entry count so long browsing sessions cannot retain every page seen.
 */
internal class BoundedLruCache<K, V>(private val maxEntries: Int) {
    init {
        require(maxEntries > 0) { "maxEntries must be positive" }
    }

    private val lock = SynchronizedObject()
    private val entries = LinkedHashMap<K, V>(16, 0.75f, true)

    operator fun get(key: K): V? = synchronized(lock) { entries[key] }

    operator fun set(key: K, value: V) {
        synchronized(lock) {
            entries[key] = value
            while (entries.size > maxEntries) {
                val iterator = entries.entries.iterator()
                if (!iterator.hasNext()) break
                iterator.next()
                iterator.remove()
            }
        }
    }

    fun remove(key: K): V? = synchronized(lock) { entries.remove(key) }

    fun clear() {
        synchronized(lock) { entries.clear() }
    }

    fun entriesSnapshot(): List<Pair<K, V>> =
        synchronized(lock) { entries.entries.map { it.key to it.value } }
}
