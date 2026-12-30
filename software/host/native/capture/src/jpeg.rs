//! The end of a JPEG frame.

/// The frame without the zero bytes after its end. A camera sends blocks of a fixed size: after the
/// end of the picture (FF D9) the block has zero bytes. A frame with no such end is not changed:
/// it is damaged, and the decoder tells it.
pub fn trimmed(data: &[u8]) -> &[u8] {
    let used = data.iter().rposition(|&b| b != 0).map_or(0, |last| last + 1);
    let picture = &data[..used];
    if picture.ends_with(&[0xFF, 0xD9]) {
        picture
    } else {
        data
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_zero_bytes_after_the_end_go_away() {
        let picture = [0xFF, 0xD8, 5, 0, 0, 0xFF, 0xD9];
        assert_eq!(trimmed(&picture), picture);
        for n in [1, 2, 700] {
            let mut block = picture.to_vec();
            block.resize(picture.len() + n, 0);
            assert_eq!(trimmed(&block), picture);
        }
    }

    #[test]
    fn a_frame_without_an_end_is_not_changed() {
        let two = [0xFF, 0xD9, 0, 7, 0]; // the end is not the last thing before the zero bytes
        for data in [&[][..], &[0, 0], &[0xD9], &[0xFF, 0xD8, 5, 0], &[0xFF, 0], &two] {
            assert_eq!(trimmed(data), data);
        }
    }
}
