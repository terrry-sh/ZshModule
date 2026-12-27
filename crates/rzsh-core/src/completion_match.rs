//! Match strength for completion labels and pager searches.
pub(crate) struct Query<'a> {
    text: &'a str,
    folded: String,
}

impl<'a> Query<'a> {
    pub(crate) fn new(text: &'a str) -> Self {
        Self {
            text,
            folded: text.to_lowercase(),
        }
    }

    pub(crate) fn prefix_rank(&self, label: &str) -> Option<u8> {
        if label == self.text {
            return Some(0);
        }
        if label.starts_with(self.text) {
            return Some(2);
        }
        let folded = label.to_lowercase();
        if folded == self.folded {
            Some(1)
        } else if folded.starts_with(&self.folded) {
            Some(3)
        } else {
            None
        }
    }

    pub(crate) fn pager_rank(&self, label: &str, description: &str) -> Option<u8> {
        if let Some(rank) = self.prefix_rank(label) {
            return Some(rank);
        }
        let folded = label.to_lowercase();
        if folded.contains(&self.folded) {
            return Some(4);
        }
        let mut chars = folded.chars();
        if self
            .folded
            .chars()
            .all(|needle| chars.by_ref().any(|ch| ch == needle))
        {
            return Some(5);
        }
        description
            .to_lowercase()
            .contains(&self.folded)
            .then_some(6)
    }
}
