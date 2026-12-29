import {useEffect, useRef, useState} from "react";
import type {Matches} from "./conversationClient";
import type {MuseV9Model} from "./shellModel";

type Results = Matches & {term:string;room?:string;loading?:boolean;error?:string};

export function useMessageSearch(m:MuseV9Model, query:string, room?:string) {
  const {search,reload} = m.org;
  const term = query.trim();
  const [result,update] = useState<Results>();
  const [request,set] = useState<{term:string;room?:string;cursor?:number}>();
  const previous = useRef<Results|undefined>(undefined);
  useEffect(() => {
    if (!search || !term || term.length > 96) {
      previous.current = undefined;
      update(undefined);
      return;
    }
    let active = true;
    const old = previous.current;
    const cursor = request?.term === term && request.room === room && old?.term === term &&
      old.room === room && old.next === request.cursor ? request.cursor : undefined;
    const base = cursor && old ? old.hits : [];
    if (!cursor) previous.current = undefined;
    update({term,room,hits:base,next:null,loading:true});
    const delay = setTimeout(() => {
      void search(term,cursor,room).then(({hits,next}) => {
        if (!active) return;
        const found = {term,room,hits:[...base,...hits],next};
        previous.current = found;
        update(found);
      }).catch(e => {
        if (!active) return;
        if (e?.denied) reload(e);
        previous.current = undefined;
        update({term,room,hits:[],next:null,error:"对话记录暂时无法读取"});
      });
    },cursor ? 0 : 240);
    return () => {active = false;clearTimeout(delay);};
  },[term,search,room,request,reload]);
  const current = search && result?.term === term && result.room === room ? result : undefined;
  return {hits:current?.hits ?? [], error:current?.error,
    loading:!!(search && term && term.length <= 96 && (!current || current.loading)),
    more:current?.next ? () => set({term,room,cursor:current.next!}) : undefined,
    retry:() => set({term,room})};
}
