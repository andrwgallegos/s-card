// Smriti example: validate a local preference without any server request.
export function selectLocalProfile(profileId, availableProfiles) {
  const profile = availableProfiles.find(p => p.profile_id === profileId);
  if (!profile) throw new Error('Choose a listed profile.');
  localStorage.setItem('scard-profile', profile.profile_id);
  return profile;
}
