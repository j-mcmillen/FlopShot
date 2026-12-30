//! The handles of Python: numbers and not addresses. A number is never used again, thus a wrong
//! handle and the handle of a closed camera are errors and not an access to free memory.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex, PoisonError};

pub struct Table<T> {
    entries: Mutex<(i64, BTreeMap<i64, Arc<T>>)>,
}

impl<T> Table<T> {
    pub const fn new() -> Self {
        Self {
            entries: Mutex::new((0, BTreeMap::new())),
        }
    }

    /// The new handle: 1 or more.
    pub fn add(&self, value: Arc<T>) -> i64 {
        let mut entries = self.entries.lock().unwrap_or_else(PoisonError::into_inner);
        entries.0 += 1;
        let handle = entries.0;
        entries.1.insert(handle, value);
        handle
    }

    pub fn get(&self, handle: i64) -> Option<Arc<T>> {
        let entries = self.entries.lock().unwrap_or_else(PoisonError::into_inner);
        entries.1.get(&handle).cloned()
    }

    /// Only the first call for a handle gives the value.
    pub fn remove(&self, handle: i64) -> Option<Arc<T>> {
        let mut entries = self.entries.lock().unwrap_or_else(PoisonError::into_inner);
        entries.1.remove(&handle)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_handle_is_good_until_it_is_removed_and_never_again() {
        let table = Table::new();
        let (a, b) = (table.add(Arc::new("a")), table.add(Arc::new("b")));
        assert!(a > 0 && b > 0 && a != b);
        assert_eq!(table.get(a).as_deref(), Some(&"a"));
        let held = table.get(a); // a call that still runs
        assert_eq!(table.remove(a).as_deref(), Some(&"a"));
        assert!(table.get(a).is_none() && table.remove(a).is_none());
        assert_eq!(held.as_deref(), Some(&"a"));
        assert!(table.add(Arc::new("c")) > b);
        for wrong in [0, -1, a, 99, i64::MAX, i64::MIN] {
            assert!(table.get(wrong).is_none() && table.remove(wrong).is_none());
        }
        assert_eq!(table.get(b).as_deref(), Some(&"b"));
    }
}
