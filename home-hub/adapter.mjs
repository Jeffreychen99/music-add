import {Music} from './projects.mjs';
export const sources={'img-src':['https://i.ytimg.com'],'frame-src':['https://www.youtube.com']};
export function create({root}) { return new Music(root); }
export function transform(code) {return code.replaceAll('"/api/','"/music/api/').replaceAll('"/media/','"/music/media/');}
